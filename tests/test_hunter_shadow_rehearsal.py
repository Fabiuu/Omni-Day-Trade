"""Ensaio finito offline do caçador (fase 0) v2: owner/IPC/cleanup/root/
sentinela + runner/relatório. Offline, sem rede — o filho bloqueia socket.
Hooks de teste chegam ao filho SÓ via GO.json (nunca CLI)."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from engine.jobs import hunter_shadow_rehearsal as r

REPO = Path(__file__).resolve().parents[1]

FAST = {"poll": 0.05, "ready_deadline": 60, "safety": 180,
        "drain": 0.5, "terminate": 0.2, "kill": 0.2}


# --- fakes de processo -------------------------------------------------------
class FakeProc:
    """Popen fake: registra terminate/kill; controlável pelo teste."""

    def __init__(self, argv, **kw):
        self.argv = argv
        self.kw = kw
        self.returncode = None
        self.terminated = False
        self.killed = False
        self._dead_after = kw.get("_dead_after", None)
        self.root = Path(argv[argv.index("--root") + 1])
        self.on_start = kw.get("_on_start")
        if self.on_start:
            self.on_start(self.root)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired(cmd=self.argv, timeout=timeout)
        return self.returncode

    def terminate(self):
        self.terminated = True
        if self.returncode is None:
            self.returncode = -15

    def kill(self):
        self.killed = True
        if self.returncode is None:
            self.returncode = -9


def _fake_popen(on_start=None, **fkw):
    def factory(argv, **kw):
        kw.update(fkw)
        kw["_on_start"] = on_start
        return FakeProc(argv, **kw)
    return factory


def _write_valid_handshake(root: Path, session: str, ack_over=None, rc=0):
    """READY + SENTINEL válidos e ACK (default ok) no root da sessão."""
    r._ipc_write(root, "READY.json", {"session": session, "cycles": 3})
    r._ipc_write(root, "SENTINEL.json", {
        "session": session, "network_blocked": True, "env_denied_names": [],
        "modules_pre_import": [], "modules_post_import": [],
        "import_surface_violations": [], "ok": True,
        "frase": r._SENTINEL_PHRASE})
    ack = {
        "session": session, "status": "ok", "scan": "on", "cycles_done": 3,
        "receipts_written": 75,
        "candles_digest_before": "a" * 64, "candles_digest_after": "a" * 64,
        "candles_inalteradas": True, "denied_ops": [],
        "metrics": [{"cycle": i, "cutoff": c, "wall_s": 1.0, "cpu_s": 0.9,
                     "lock_s": 0.001} for i, c in enumerate(r._CUTOFFS)],
        "wall_total_s": 3.0, "cpu_total_s": 2.7, "db_bytes": 1024}
    ack.update(ack_over or {})
    r._ipc_write(root, "ACK.json", ack)


# --- ensaio completo (real, lento) -------------------------------------------
@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ensaio_completo_ok(tmp_path):
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST, tree_id="test-tree")
    assert report["resultado"] == "ok", json.dumps(report, ensure_ascii=False)[:2000]
    assert report["receipts"]["confere"] is True
    assert report["receipts"]["por_resultado"] == {
        "observado": 3, "sem_dados": 3, "gap": 3, "sem_padrao": 66}
    assert report["baseline"]["ok"] is True
    assert report["baseline"]["candles_identicos"] is True
    assert report["baseline"]["journal_off_vazio"] is True
    assert report["integridade"]["candles_inalteradas"] is True
    assert report["integridade"]["denied_count"] == 0
    assert report["metricas_verificadas"] is True
    assert all(s["reaped"] for s in report["sessions"].values())
    assert all(s.get("sentinel_ok") for s in report["sessions"].values())
    # preservação: hashes listados, nada apagado
    hashes = report["preservacao"]["hashes_sha256"]
    assert any(k.endswith("rehearsal.db") for k in hashes)
    assert (tmp_path / "ensaio" / "report.json").exists()
    # root 0700, arquivos 0600
    import stat as st
    assert st.S_IMODE((tmp_path / "ensaio").stat().st_mode) == 0o700
    assert st.S_IMODE((tmp_path / "ensaio" / "session-on").stat().st_mode) == 0o700
    # sentinelas registradas no filho
    sentinel = json.loads((tmp_path / "ensaio" / "session-on" / "SENTINEL.json").read_text())
    assert sentinel["ok"] is True and sentinel["network_blocked"] is True
    assert "nenhum caminho de compra observado no ensaio fechado" in sentinel["frase"]
    # recibos: bucket FECHADO (observado_em+900<=cutoff<=escaneado)
    conn = sqlite3.connect(str(tmp_path / "ensaio" / "session-on" / "rehearsal.db"))
    try:
        rows = conn.execute(
            "SELECT payload FROM journal WHERE kind='hunter_scan_receipt'").fetchall()
        assert len(rows) == 75
        for (p,) in rows:
            d = json.loads(p)
            assert d["cutoff_avaliado"] <= d["escaneado_em"]
            if d["result"] in ("observado", "sem_padrao", "gap"):
                assert d["observado_em"] + 900 <= d["cutoff_avaliado"]
            else:
                assert d["observado_em"] is None
    finally:
        conn.close()


def test_root_reutilizado_rejeitado(tmp_path):
    root = tmp_path / "ensaio"
    root.mkdir()
    (root / "lixo").write_text("x")
    with pytest.raises(r.RehearsalError):
        r.run_rehearsal(REPO, root, timings=FAST)


def test_root_symlink_rejeitado(tmp_path):
    alvo = tmp_path / "real"
    alvo.mkdir()
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    with pytest.raises(r.RehearsalError):
        r.run_rehearsal(REPO, link / "ensaio", timings=FAST)


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_stop_sticky_filho_para_com_status_stopped(tmp_path):
    timings = dict(FAST, test_hooks={"stop_before_cycle": 1})
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=timings)
    on = report["sessions"]["on"]
    assert on["status"] == "stopped"
    assert on["reaped"] is True
    assert report["resultado"] == "falhou"  # stop não é sucesso completo
    assert (Path(on["root"]) / "rehearsal.db").exists()


def test_kill_forcado_nunca_e_sucesso(tmp_path):
    """Filho travado (hook hang): safety curto, STOP escrito ANTES do reap,
    escalonamento drain->terminate->kill. Rápido (sem espera de 370s)."""
    timings = dict(FAST, safety=1, drain=0.2, terminate=0.2, kill=0.2,
                   test_hooks={"hang": True})
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=timings)
    on = report["sessions"]["on"]
    assert on["status"] == "failed"
    assert on["reap_stage"] in ("terminated", "killed", "cleanup_unconfirmed")
    assert report["resultado"] == "falhou"
    # STOP sticky escrito antes do reap
    assert (Path(on["root"]) / "STOP.json").exists()
    assert report["preservacao"]["hashes_sha256"]


def test_fixture_deterministica():
    a = r._fixture_buckets("frxEURUSD", 0)
    b = r._fixture_buckets("frxEURUSD", 0)
    assert a == b and len(a) == r.REHEARSAL_BUCKETS900
    assert len(r._fixture_buckets("frxAUDCHF", 1)) == 30
    gap = r._fixture_buckets("frxAUDJPY", 2)
    assert len(gap) == r.REHEARSAL_BUCKETS900 - 10


def test_tally_esperado_soma_75():
    per, total = r.expected_receipt_tally()
    assert sum(per.values()) == 25 and sum(total.values()) == 75


# --- canário A: rc != 0 + ACK não correlato NUNCA é sucesso -------------------
def _fake_factory_com_handshake(on_start, rc):
    def factory(argv, **kw):
        proc = FakeProc(argv, _on_start=on_start, **kw)
        proc.returncode = rc
        return proc
    return factory


def test_canario_a_rc9_e_ack_sessao_errada(tmp_path):
    """READY/SENTINEL válidos, ACK com session ERRADA, rc 9: NUNCA ok."""
    def start(root):
        _write_valid_handshake(root, "rehearsal-on",
                               ack_over={"session": "WRONG_SESSION"})
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST,
                             popen=_fake_factory_com_handshake(start, rc=9))
    on = report["sessions"]["on"]
    assert on["status"] == "failed", json.dumps(on)[:600]
    assert report["resultado"] == "falhou"
    assert on["reaped"] is True


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_canario_a_ack_sessao_errada_rc0_rejeitado(tmp_path):
    """ACK com session errada MESMO com rc 0: ACK_INVALID, nunca ok."""
    def start(root):
        _write_valid_handshake(root, "rehearsal-on",
                               ack_over={"session": "WRONG_SESSION"})
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST,
                             popen=_fake_factory_com_handshake(start, rc=0))
    on = report["sessions"]["on"]
    assert on["status"] == "failed" and "ack.session" in on["reason"]
    assert report["resultado"] == "falhou"


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_canario_a_rc9_com_ack_ok_nao_e_sucesso(tmp_path):
    def start(root):
        _write_valid_handshake(root, "rehearsal-on")

    def factory(argv, **kw):
        proc = FakeProc(argv, _on_start=start, **kw)
        proc.returncode = 9
        return proc
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST, popen=factory)
    on = report["sessions"]["on"]
    assert on["status"] == "failed" and on["reason"].startswith("RC_NAO_ZERO")
    assert report["resultado"] == "falhou"


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_canario_a_ack_shape_quebrado_rejeitado(tmp_path):
    def start(root):
        _write_valid_handshake(root, "rehearsal-on",
                               ack_over={"cycles_done": "3"})  # tipo errado

    def factory(argv, **kw):
        proc = FakeProc(argv, _on_start=start, **kw)
        proc.returncode = 0
        return proc
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST, popen=factory)
    on = report["sessions"]["on"]
    assert on["status"] == "failed" and "ACK_INVALID" in on["reason"]


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_sentinel_invalido_bloqueia_resultado(tmp_path):
    def start_bad(root):
        r._ipc_write(root, "READY.json", {"session": "rehearsal-on", "cycles": 3})
        r._ipc_write(root, "SENTINEL.json", {
            "session": "rehearsal-on", "network_blocked": False,
            "env_denied_names": [], "modules_pre_import": [],
            "modules_post_import": [], "import_surface_violations": [],
            "ok": True, "frase": r._SENTINEL_PHRASE})
        r._ipc_write(root, "ACK.json", {})

    def factory(argv, **kw):
        proc = FakeProc(argv, _on_start=start_bad, **kw)
        proc.returncode = 0
        return proc
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST, popen=factory)
    on = report["sessions"]["on"]
    assert on["status"] == "failed" and "SENTINEL_INVALID" in on["reason"]


# --- IPC estrito ---------------------------------------------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_duplicado_rejeitado(tmp_path):
    r._ipc_write(tmp_path, "X.json", {"a": 1})
    with pytest.raises(r.RehearsalError):
        r._ipc_write(tmp_path, "X.json", {"a": 2})
    assert r._ipc_read(tmp_path, "X.json") == {"a": 1}


def test_ipc_symlink_rejeitado(tmp_path):
    alvo = tmp_path / "alvo.json"
    alvo.write_text('{"a": 1}')
    (tmp_path / "L.json").symlink_to(alvo)
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "L.json")


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_json_duplo_rejeitado(tmp_path):
    (tmp_path / "D.json").write_text('{"a": 1}\n{"b": 2}\n')
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "D.json")


def test_ipc_cap_rejeitado(tmp_path):
    (tmp_path / "BIG.json").write_text('{"a": "%s"}' % ("x" * (r.IPC_CAP_BYTES + 10)))
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "BIG.json")


# --- owner: exceção do pai NUNCA perde o filho --------------------------------
def test_excecao_no_fluxo_recolhe_filho(tmp_path, monkeypatch):
    vivo = {}

    def factory(argv, **kw):
        proc = FakeProc(argv, **kw)
        vivo["proc"] = proc
        return proc

    original_read = r._ipc_read

    def read_com_falha(root, name):
        if name == "READY.json":
            raise OSError("falha de leitura forçada")
        return original_read(root, name)

    monkeypatch.setattr(r, "_ipc_read", read_com_falha)
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST, popen=factory)
    on = report["sessions"]["on"]
    assert on["status"] == "failed"
    assert vivo["proc"].terminated or vivo["proc"].killed or vivo["proc"].returncode is not None
    assert on["reaped"] is True


def test_off_nao_inicia_com_on_unconfirmed(tmp_path):
    """Filho que NUNCA morre: ON fica cleanup_unconfirmed e OFF nem inicia."""
    def factory(argv, **kw):
        proc = FakeProc(argv, **kw)
        proc.wait = lambda timeout=None: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(cmd=argv, timeout=timeout))
        proc.terminate = lambda: None
        proc.kill = lambda: None
        return proc
    timings = dict(FAST, ready_deadline=0.3, drain=0.1, terminate=0.1, kill=0.1)
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=timings, popen=factory)
    assert report["sessions"]["on"]["reap_stage"] == "cleanup_unconfirmed"
    assert report["sessions"]["off"]["status"] == "skipped"
    assert report["resultado"] == "falhou"


def test_start_unconfirmed_popen_falhou(tmp_path):
    def factory(argv, **kw):
        raise OSError("sem processo")
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST, popen=factory)
    on = report["sessions"]["on"]
    assert on["status"] == "failed" and "START_UNCONFIRMED" in on["reason"]
    assert on["reaped"] is False
    assert report["sessions"]["off"]["status"] == "skipped"


# --- validação fechada de ACK (canários de latência/lock) ---------------------
def _ack_base():
    return {"session": "rehearsal-on", "status": "ok", "scan": "on",
            "cycles_done": 3, "receipts_written": 75,
            "candles_digest_before": "a" * 64, "candles_digest_after": "a" * 64,
            "candles_inalteradas": True, "denied_ops": [],
            "metrics": [{"cycle": i, "cutoff": c, "wall_s": 1.0, "cpu_s": 0.9,
                         "lock_s": 0.001} for i, c in enumerate(r._CUTOFFS)],
            "wall_total_s": 3.0, "cpu_total_s": 2.7, "db_bytes": 1024}


def test_ack_valido_passa():
    assert r._validate_ack(_ack_base(), "rehearsal-on", "on") == []


def test_ack_latencia_acima_do_deadline_rejeitada():
    ack = _ack_base()
    ack["metrics"][1]["wall_s"] = r.CYCLE_DEADLINE_S + r.CYCLE_WALL_TOL_S + 1
    assert "metric.wall_s" in r._validate_ack(ack, "rehearsal-on", "on")


def test_ack_lock_acima_do_aviso_rejeitado():
    ack = _ack_base()
    ack["metrics"][0]["lock_s"] = 5.0
    assert "metric.lock_s" in r._validate_ack(ack, "rehearsal-on", "on")


def test_ack_db_acima_do_cap_rejeitado():
    ack = _ack_base()
    ack["db_bytes"] = r.DB_CAP_BYTES + 1
    assert "ack.db_bytes" in r._validate_ack(ack, "rehearsal-on", "on")


def test_ack_chave_extra_rejeitada():
    ack = _ack_base()
    ack["tree"] = "x"
    assert r._validate_ack(ack, "rehearsal-on", "on") == ["ack.keys"]


# --- canário 1: tipos exatos/finitude/bounds no ACK ---------------------------
def test_ack_nan_e_bool_e_infinito_rejeitados():
    ack = _ack_base()
    ack["metrics"][0]["wall_s"] = float("nan")
    assert "metric.wall_s" in r._validate_ack(ack, "rehearsal-on", "on")
    ack = _ack_base()
    ack["metrics"][0]["cpu_s"] = True  # bool NÃO é número
    assert "metric.cpu_s" in r._validate_ack(ack, "rehearsal-on", "on")
    ack = _ack_base()
    ack["wall_total_s"] = float("inf")
    assert "ack.wall_total_s" in r._validate_ack(ack, "rehearsal-on", "on")
    ack = _ack_base()
    ack["cpu_total_s"] = True
    assert "ack.cpu_total_s" in r._validate_ack(ack, "rehearsal-on", "on")
    ack = _ack_base()
    ack["wall_total_s"] = 601.0  # acima do wall 600
    assert "ack.wall_total_s" in r._validate_ack(ack, "rehearsal-on", "on")


def test_ack_lock_menos_um_incompativel_com_ok():
    ack = _ack_base()
    ack["metrics"][1]["lock_s"] = -1  # BEGIN não observado em ciclo "ok"
    assert "ack.lock_nao_observado" in r._validate_ack(ack, "rehearsal-on", "on")


# --- canário 3: IPC decoder limitado + publicação atômica ---------------------
@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_chave_duplicada_rejeitada(tmp_path):
    (tmp_path / "D.json").write_text('{"session": "a", "session": "b"}')
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "D.json")


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_nan_rejeitado(tmp_path):
    (tmp_path / "N.json").write_text('{"wall_s": NaN}')
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "N.json")


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_depth_cap(tmp_path):
    profundo = json.dumps({"a": None})
    for _i in range(40):
        profundo = json.dumps({"a": json.loads(profundo)})
    (tmp_path / "P.json").write_text(profundo)
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "P.json")


def test_ipc_part_nao_e_publicado(tmp_path):
    """Só existe .part (escrita incompleta): leitor NÃO vê mensagem."""
    (tmp_path / "X.json.part").write_text('{"session": "s"}\n')
    assert r._ipc_read(tmp_path, "X.json") is None


def test_ipc_publicacao_exclusiva(tmp_path):
    r._ipc_write(tmp_path, "G.json", {"session": "s"})
    with pytest.raises(r.RehearsalError):
        r._ipc_write(tmp_path, "G.json", {"session": "s2"})
    # duplicata: AMBOS preservados — final antigo intacto, .part novo intacto
    assert json.loads((tmp_path / "G.json").read_text())["session"] == "s"
    assert json.loads((tmp_path / "G.json.part").read_text())["session"] == "s2"


def test_ipc_part_preexistente_preservado(tmp_path):
    """Resto de crash (.part) é evidência: NUNCA apagado nem sobrescrito."""
    part = tmp_path / "X.json.part"
    part.write_text("PARCIAL-EVIDENCIA")
    with pytest.raises(r.RehearsalError):
        r._ipc_write(tmp_path, "X.json", {"session": "s"})
    assert part.read_text() == "PARCIAL-EVIDENCIA"
    assert not (tmp_path / "X.json").exists()


# --- canário bloqueio 3: special files e corridas no _ipc_read ----------------
@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_fifo_sem_writer_falha_rapido(tmp_path):
    """FIFO sem writer: lstat rejeita ANTES do open (open bloquearia)."""
    import time as _t
    os.mkfifo(str(tmp_path / "F.json"))
    ini = _t.monotonic()
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "F.json")
    assert _t.monotonic() - ini < 2.0


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_socket_rejeitado(tmp_path):
    import socket as _s
    s = _s.socket(_s.AF_UNIX)
    try:
        s.bind(str(tmp_path / "S.json"))
        with pytest.raises(r.RehearsalError):
            r._ipc_read(tmp_path, "S.json")
    finally:
        s.close()


def test_ipc_symlink_rejeitado(tmp_path):
    alvo = tmp_path / "alvo.json"
    alvo.write_text('{"session": "s"}')
    os.symlink(str(alvo), str(tmp_path / "L.json"))
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "L.json")


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_hardlink_extra_rejeitado(tmp_path):
    alvo = tmp_path / "H.json"
    alvo.write_text('{"session": "s"}')
    os.link(str(alvo), str(tmp_path / "h1"))
    os.link(str(alvo), str(tmp_path / "h2"))  # nlink = 3
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "H.json")


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_ipc_troca_entre_lstat_e_open(tmp_path, monkeypatch):
    """Arquivo trocado na janela lstat->open: dev/ino divergem, rejeitado."""
    a = tmp_path / "A.json"
    b = tmp_path / "B.json"
    a.write_text('{"session": "a"}')
    b.write_text('{"session": "b"}')
    open_real = os.open

    def trocado(path, flags, *args):
        if str(path).endswith("A.json"):
            path = str(b)
        return open_real(path, flags, *args)

    monkeypatch.setattr(os, "open", trocado)
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "A.json")


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_json_float_overflow_rejeitado(tmp_path):
    """1e999 vira inf no parse_float (parse_constant NÃO pega): rejeitado."""
    (tmp_path / "I.json").write_text('{"x": 1e999}')
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "I.json")
    (tmp_path / "I2.json").write_text('{"x": -1e999}')
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "I2.json")
    (tmp_path / "I3.json").write_text('{"x": {"y": [1e999]}}')
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "I3.json")


def test_serializer_rejeita_nao_finito(tmp_path):
    with pytest.raises(ValueError):
        r._ipc_write(tmp_path, "N.json", {"v": float("nan")})
    with pytest.raises(ValueError):
        r._ipc_write(tmp_path, "N.json", {"v": float("inf")})
    assert not (tmp_path / "N.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_json_2000_niveis_prescan(tmp_path):
    """2000 níveis cabem em 1MB: pre-scan rejeita ANTES do RecursionError."""
    profundo = '{"a": ' + "[" * 2000 + "]" * 2000 + "}"
    (tmp_path / "R.json").write_text(profundo)
    with pytest.raises(r.RehearsalError):
        r._ipc_read(tmp_path, "R.json")


# --- canário bloqueio 3: GO com deadline monotonic absoluto -------------------
def _go_base(agora=1000.0, safety=30.0):
    return {"session": "rehearsal-on", "safety_s": safety,
            "go_start_mono": agora, "go_deadline_mono": agora + safety,
            "hooks": {}}


def test_go_valido_retorna_deadline_absoluto():
    problemas, deadline, hooks = r._validate_go(_go_base(), "rehearsal-on",
                                                1001.0)
    assert problemas == [] and deadline == 1030.0 and hooks == {}


def test_go_expirado_rejeitado():
    problemas, deadline, _h = r._validate_go(_go_base(), "rehearsal-on",
                                             2000.0)
    assert "go.expirado_ou_relogio_divergente" in problemas
    assert deadline is None


def test_go_start_no_futuro_rejeitado():
    problemas, _d, _h = r._validate_go(_go_base(), "rehearsal-on", 500.0)
    assert "go.expirado_ou_relogio_divergente" in problemas


def test_go_deadline_incoerente_rejeitado():
    go = _go_base()
    go["go_deadline_mono"] += 5.0  # != start + safety
    problemas, _d, _h = r._validate_go(go, "rehearsal-on", 1001.0)
    assert "go.deadline_incoerente" in problemas


def test_go_tipos_exatos_bool_rejeitado():
    go = _go_base()
    go["safety_s"] = True
    problemas, _d, _h = r._validate_go(go, "rehearsal-on", 1001.0)
    assert "go.safety_s" in problemas


@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_sucesso_conferido_contra_deadline_absoluto(tmp_path, monkeypatch):
    """Validação lenta pós-ACK NUNCA produz ok depois do deadline absoluto
    (sucesso checado no fim, não só no loop pré-ACK)."""
    import time
    root_pai = tmp_path / "pai"
    root_pai.mkdir()

    class FakeClock:
        def __init__(self):
            self.t = time.monotonic()

        def monotonic(self):
            return self.t

        def sleep(self, seconds):
            self.t += seconds

        def __getattr__(self, name):
            return getattr(time, name)

    fake = FakeClock()

    def start(root):
        _write_valid_handshake(root, "rehearsal-off", ack_over={
            "scan": "off", "cycles_done": 0, "receipts_written": 0,
            "metrics": []})

    owner = r.SessionOwner(root_pai, "off",
                           dict(FAST, safety=1.0, test_hooks={}),
                           _fake_factory_com_handshake(start, rc=0))
    valida_real = r._validate_ack

    def lenta(ack, session, scan):
        fake.t += 1.5  # estoura o deadline DEPOIS do ACK válido
        return valida_real(ack, session, scan)

    monkeypatch.setattr(r, "_validate_ack", lenta)
    monkeypatch.setattr(r, "time", fake)
    out = owner.collect({"sig": None})
    assert out["status"] == "failed"
    assert "DEADLINE_ABSOLUTO_EXCEDIDO" in out["reason"]
    assert out["reaped"] is True


# --- canário bloqueio 4: ROOT_CAP prevalece sobre ok -------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="job POSIX (fifo/socket/hardlink/SIGALRM); sai junto com o job")
def test_root_cap_prevalece_sobre_ok(tmp_path):
    """Filho deixa sparse oversize (ROOT_CAP+1), ACK válido, rc 0: o pai
    confere o root DE FATO (não via ACK) e NUNCA retorna ok."""
    def start(root):
        _write_valid_handshake(root, "rehearsal-on")
        with open(str(root / "oversize.bin"), "wb") as f:
            f.truncate(r.ROOT_CAP_BYTES + 1)  # sparse: 62.915.612 > cap

    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=FAST,
                             popen=_fake_factory_com_handshake(start, rc=0))
    on = report["sessions"]["on"]
    assert on["status"] == "failed", json.dumps(on)[:600]
    assert "ROOT_CAP" in on["reason"]
    assert on["reaped"] is True
    assert report["resultado"] == "falhou"


# --- owner: sinal REAL processado no loop, OFF não inicia ---------------------
def test_sinal_real_sigterm_stop_e_sem_off(tmp_path):
    import os
    import signal as _sig
    import threading
    timings = dict(FAST, safety=30, test_hooks={"hang": True})

    def manda_sinal():
        import time as _t
        _t.sleep(6)  # após SETUP/FIXTURE do filho real
        os.kill(os.getpid(), _sig.SIGTERM)

    t = threading.Thread(target=manda_sinal, daemon=True)
    t.start()
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=timings)
    t.join(timeout=15)
    on = report["sessions"]["on"]
    assert on["status"] == "failed"
    assert report["sessions"]["off"]["status"] == "skipped"
    assert report["resultado"] == "falhou"
    assert report.get("interrompido_por_sinal") is True
    assert (Path(on["root"]) / "STOP.json").exists()


# --- registry de handles retidos ----------------------------------------------
def test_registry_retem_unconfirmed_e_limpa_depois(tmp_path):
    def factory(argv, **kw):
        proc = FakeProc(argv, **kw)
        proc.wait = lambda timeout=None: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(cmd=argv, timeout=timeout))
        proc.terminate = lambda: None
        proc.kill = lambda: None
        return proc
    timings = dict(FAST, ready_deadline=0.3, drain=0.1, terminate=0.1, kill=0.1)
    r._RETAINED.clear()
    report = r.run_rehearsal(REPO, tmp_path / "ensaio", timings=timings, popen=factory)
    assert report["handles_retidos"]
    assert report["handles_retidos"][0]["reason"] == "cleanup_unconfirmed"
    assert "proc" not in report["handles_retidos"][0]  # handle não exposto
    restantes = r.cleanup_retained()
    assert isinstance(restantes, list)
    r._RETAINED.clear()
