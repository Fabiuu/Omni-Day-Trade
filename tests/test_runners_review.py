"""Regressões da revisão do dev (itens 1-4 do primeiro bloco + backup runner).
Sem rede externa: redirect testado em servidor localhost; chaves falsas."""
import importlib.util
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from engine.ops.http_fetchers import (
    CreditBudget, FetchError, default_fetchers, make_fetcher, urllib_transport)

ROOT = Path(__file__).resolve().parents[1]


def _load(script):
    spec = importlib.util.spec_from_file_location("runner", ROOT / "scripts" / script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Redirector(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        type(self).hits.append((self.path, dict(self.headers)))
        if self.path == "/":
            self.send_response(302)
            self.send_header("Location", "/alvo")
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


def test_redirect_recusado_e_segredo_nao_viaja():
    _Redirector.hits = []
    srv = HTTPServer(("127.0.0.1", 0), _Redirector)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(FetchError, match="redirect_refused"):
            urllib_transport(f"http://127.0.0.1:{srv.server_port}/", 5.0, 1024,
                             {"X-CMC_PRO_API_KEY": "segredo-falso"})
        # o header NUNCA chega ao destino do redirect
        assert [p for p, _ in _Redirector.hits] == ["/"]
    finally:
        srv.shutdown()


def test_transport_exige_https():
    with pytest.raises(ValueError):
        urllib_transport("ftp://example.invalid/x", 5.0, 1024, None)


def test_budget_string_e_bool_sao_corrupcao(tmp_path):
    for ruim in ('{"2026-11": "5"}', '{"2026-11": true}', '{"2026-11": -1}',
                 '{"2026-11": 10000000000}', '{"2026/11": 1}'):
        p = tmp_path / "b.json"
        p.write_text(ruim)
        with pytest.raises(FetchError, match="budget_file_corrupt"):
            CreditBudget(p, 10, clock=lambda: 1794088800).spend(1)


def test_budget_lock_e_escrita_atomica(tmp_path):
    p = tmp_path / "b.json"
    b1 = CreditBudget(p, 10, clock=lambda: 1794088800)
    b2 = CreditBudget(p, 10, clock=lambda: 1794088800)
    assert b1.spend(3) == 3
    assert b2.spend(3) == 6  # segundo processo enxerga o gasto do primeiro
    assert json.loads(p.read_text())["2026-11"] == 6
    assert not (tmp_path / "b.json.tmp").exists()
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_cooldown_conta_tentativa_falha():
    calls = []

    def net(*a):
        calls.append(1)
        raise FetchError("falhou")

    f = make_fetcher("https://example.invalid/", transport=net, clock=lambda: 1000)
    for _ in range(2):
        with pytest.raises(FetchError):
            f()
    assert len(calls) == 1  # segunda chamada morre no cooldown, sem rede


def test_run_coletor_instancia_fetchers_uma_vez(tmp_path, monkeypatch):
    rc = _load("run_coletor.py")
    kf = tmp_path / "k"
    kf.write_bytes(b"k" * 32)
    os.chmod(kf, 0o600)
    chamadas = {"factory": 0, "budget": None}

    def fake_factory(**kw):
        chamadas["factory"] += 1
        return {"vix": lambda: "DATE,OPEN,HIGH,LOW,CLOSE\n"}

    monkeypatch.setattr(rc.http_fetchers, "default_fetchers", fake_factory)
    rc.MAX_RUNTIME_S = 2
    rc.CYCLE_S = 1
    rc.main(str(tmp_path / "q"), str(kf))
    assert chamadas["factory"] == 1  # não recria a cada ciclo de 300s


def test_run_backup_recusa_symlink_e_nao_sobrescreve(tmp_path, monkeypatch):
    rb = _load("run_backup.py")
    monkeypatch.setenv("OMNI_BACKUP_PASS", "senha-de-teste-longa")
    monkeypatch.setattr(rb.time, "time", lambda: 1794099000)
    alvo = tmp_path / "real"
    alvo.mkdir()
    link = tmp_path / "link"
    link.symlink_to(alvo)
    staging = ROOT / "backups"
    if staging.exists():  # staging de smoke anterior não contamina o teste
        for f in staging.iterdir():
            f.unlink()
        staging.rmdir()
    with pytest.raises(ValueError, match="symlink"):
        rb.main(str(ROOT), str(link), ["docs/termos-fontes-resumo.md"])
    assert not staging.exists()  # destino inválido: nada foi criado
    (ROOT / "backups").mkdir(exist_ok=True)
    rb.main(str(ROOT), str(alvo), ["docs/termos-fontes-resumo.md"])
    primeiro = (alvo / "backup-1794099000.enc").read_bytes()
    for f in staging.iterdir():  # staging novo: o no-overwrite sob teste é o da CÓPIA
        f.unlink()
    with pytest.raises(FileExistsError):  # O_EXCL: nunca sobrescreve
        rb.main(str(ROOT), str(alvo), ["docs/termos-fontes-resumo.md"])
    assert (alvo / "backup-1794099000.enc").read_bytes() == primeiro
    # limpeza do staging do smoke
    for f in (ROOT / "backups").iterdir():
        f.unlink()
    (ROOT / "backups").rmdir()


import stat  # noqa: E402  (usado em test_budget_lock_e_escrita_atomica)


def test_retry_duplicate_preserva_bundle_bom(tmp_path, monkeypatch):
    """Bundle salvo + replay confirmado + ack que falhou: o retry vê tudo como
    duplicate e NÃO pode sobrescrever o bundle bom com um vazio."""
    import runpy
    from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue
    from engine.jobs.metric_context_cycle import drain_metric_context
    from engine.ops.coletor_fontes import collect
    seed = runpy.run_path(str(ROOT / "tests" / "test_metric_context_cycle.py"))
    now, key = seed["NOW"], seed["KEY"]
    q = LocalQueue(tmp_path)
    collect(seed["_fetchers"](), q, key, now=now)
    rx = BridgeReceiver(key, tmp_path / "replay.db", now=lambda: now)
    out = tmp_path / "ctx.json"
    ack_real = q.ack
    monkeypatch.setattr(q, "ack", lambda ids: (_ for _ in ()).throw(OSError("disco")))
    with pytest.raises(OSError):
        drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                             output=out, now=now)
    bom = out.read_bytes()
    monkeypatch.setattr(q, "ack", ack_real)
    out2 = drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                                output=out, now=now)
    assert out2.get("preserved_existing") is True
    assert out.read_bytes() == bom  # bundle intacto
    assert out2["evidence"]["accepted"]  # evidência continua lá
    assert out2["queue_remaining"] >= 0  # ack rodou no retry


def test_import_sem_fcntl_nao_quebra():
    """Windows não tem fcntl: o módulo importa mesmo assim (lock vira
    fail-closed, nunca ausente silenciosamente)."""
    import subprocess, sys
    code = ("import sys; sys.modules['fcntl'] = None; "
            "import engine.ops.http_fetchers as m; "
            "assert m.fcntl is None; "
            "from pathlib import Path; import tempfile; "
            "print('sem-fcntl-ok')")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "sem-fcntl-ok" in r.stdout


def test_queda_entre_replace_e_confirmacao_eh_idempotente(tmp_path, monkeypatch):
    """Crash DEPOIS do bundle gravado e ANTES de confirmar o replay: o retry
    revalida tudo e regrava o MESMO conteúdo (nada é duplicate fantasma nem
    evidência duplicada)."""
    import runpy
    from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue
    from engine.jobs.metric_context_cycle import drain_metric_context
    from engine.ops.coletor_fontes import collect
    seed = runpy.run_path(str(ROOT / "tests" / "test_metric_context_cycle.py"))
    now, key = seed["NOW"], seed["KEY"]
    q = LocalQueue(tmp_path)
    collect(seed["_fetchers"](), q, key, now=now)
    rx = BridgeReceiver(key, tmp_path / "replay.db", now=lambda: now)
    out = tmp_path / "ctx.json"
    confirm_real = rx.confirm_processed
    monkeypatch.setattr(rx, "confirm_processed",
                        lambda *a: (_ for _ in ()).throw(OSError("queda")))
    with pytest.raises(OSError):
        drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                             output=out, now=now)
    monkeypatch.setattr(rx, "confirm_processed", confirm_real)
    out2 = drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                                output=out, now=now)
    assert len(out2["evidence"]["accepted"]) == 1  # tudo revalidado e gravado (era 11 com fontes cripto; 1 linha VIX valida no NOW)
    # terceira passada: agora sim tudo duplicate, bundle preservado
    out3 = drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                                output=out, now=now)
    assert out3.get("preserved_existing") is True
    assert len(out3["evidence"]["accepted"]) == 1  # era 11


def test_drenos_concorrentes_mesma_fila_e_bundle(tmp_path):
    """Duas threads drenando a mesma fila/replay-db/saída: sem exceção, sem
    perda — o bundle final tem as 11 evidências uma única vez."""
    import runpy, threading
    from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue
    from engine.jobs.metric_context_cycle import drain_metric_context
    from engine.ops.coletor_fontes import collect
    seed = runpy.run_path(str(ROOT / "tests" / "test_metric_context_cycle.py"))
    now, key = seed["NOW"], seed["KEY"]
    q = LocalQueue(tmp_path)
    collect(seed["_fetchers"](), q, key, now=now)
    out = tmp_path / "ctx.json"
    erros = []

    def dreno():
        try:
            q2 = LocalQueue(tmp_path)
            rx2 = BridgeReceiver(key, tmp_path / "replay.db", now=lambda: now)
            drain_metric_context(q2, rx2, symbol="VIX", asset_class="index",
                                 output=out, now=now)
        except Exception as e:  # noqa: BLE001
            erros.append(e)

    threads = [threading.Thread(target=dreno) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert erros == []
    import json as _json
    final = _json.loads(out.read_text())
    ids = [r["source_ref"] for r in final["evidence"]["accepted"]]
    assert len(final["evidence"]["accepted"]) == 1  # era 11 com fontes cripto
    assert len(ids) == len(set(ids)) or len(final["evidence"]["accepted"]) == 1
