"""B4: supervisor, backup AEAD com restore verificado, health alert com
cooldown. Offline: senha de TESTE em env; nada é enviado a destino externo."""
import os
import sqlite3
import pytest
from engine.ops.backup import PASS_ENV, create_backup, verify_restore
from engine.ops.health_alert import HealthAlerter
from engine.ops.supervisor import Supervisor

NOW = 1_793_978_400
PASS = "senha-de-teste-b4"  # só teste local; nunca segredo real


@pytest.fixture
def senha(monkeypatch):
    monkeypatch.setenv(PASS_ENV, PASS)


@pytest.fixture
def projeto(tmp_path):
    root = tmp_path / "projeto"
    root.mkdir()
    (root / "dados.txt").write_text("conteúdo do projeto", encoding="utf-8")
    conn = sqlite3.connect(str(root / "engine.db"))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.execute("INSERT INTO t VALUES (1, 'x')")
    conn.commit()
    conn.close()
    return root


def test_backup_roundtrip_restore_verificado(tmp_path, senha, projeto):
    m = create_backup([projeto / "dados.txt", projeto / "engine.db"],
                      projeto, projeto / "backups", now=NOW,
                      destination="drive_privado_sync_local")
    assert m["sent"] is False and m["destination"] == "drive_privado_sync_local"
    r = verify_restore(projeto / "backups" / m["file"], projeto,
                       projeto / "restore")
    assert r["verified"] is True
    assert "dados.txt" in r["restored"] and "engine.db" in r["restored"]
    conn = sqlite3.connect(str(projeto / "restore" / "engine.db"))
    assert conn.execute("SELECT v FROM t WHERE id=1").fetchone()[0] == "x"
    conn.close()


def test_backup_roundtrip_destino_padrao_drive_api(tmp_path, senha, projeto,
                                                   monkeypatch):
    # v22x37l: o padrao atual (drive_api, 9fa0ecb1) e o que o instalador usa.
    # Sem credenciais o envio falha best-effort; o .enc local restaura.
    monkeypatch.delenv("OMNI_DRIVE_CREDENTIALS", raising=False)
    monkeypatch.delenv("OMNI_DRIVE_TOKEN", raising=False)
    m = create_backup([projeto / "dados.txt", projeto / "engine.db"],
                      projeto, projeto / "backups", now=NOW)
    assert m["destination"] == "drive_api" and m["sent"] is False
    r = verify_restore(projeto / "backups" / m["file"], projeto,
                       projeto / "restore")
    assert r["verified"] is True
    assert "dados.txt" in r["restored"] and "engine.db" in r["restored"]
    conn = sqlite3.connect(str(projeto / "restore" / "engine.db"))
    assert conn.execute("SELECT v FROM t WHERE id=1").fetchone()[0] == "x"
    conn.close()


def test_backup_sem_sobrescrever_e_sem_segredos(tmp_path, senha, projeto):
    create_backup([projeto / "dados.txt"], projeto, projeto / "b", now=NOW)
    with pytest.raises(ValueError):  # mesmo timestamp: não sobrescreve
        create_backup([projeto / "dados.txt"], projeto, projeto / "b", now=NOW)
    (projeto / ".env").write_text("SEGREDO=1", encoding="utf-8")
    with pytest.raises(ValueError):
        create_backup([projeto / ".env"], projeto, projeto / "b2", now=NOW)
    with pytest.raises(ValueError):
        create_backup([projeto / "dados.txt"], projeto, "/tmp/fora", now=NOW)


def test_backup_sem_senha_falha_fechado(tmp_path, monkeypatch, projeto):
    monkeypatch.delenv(PASS_ENV, raising=False)
    with pytest.raises(ValueError):
        create_backup([projeto / "dados.txt"], projeto, projeto / "b", now=NOW)
    with pytest.raises(ValueError):
        verify_restore(projeto / "x.enc", projeto, projeto / "r")


def test_backup_adulterado_detectado(tmp_path, senha, projeto):
    m = create_backup([projeto / "dados.txt"], projeto, projeto / "b", now=NOW)
    enc = projeto / "b" / m["file"]
    blob = bytearray(enc.read_bytes())
    blob[-10] ^= 0xFF  # adultera o cifrado: tag GCM deve rejeitar
    enc.write_bytes(bytes(blob))
    with pytest.raises(ValueError):
        verify_restore(enc, projeto, projeto / "restore")
    assert not (projeto / "restore" / "dados.txt").exists()


def test_backup_senha_errada_falha(tmp_path, senha, monkeypatch, projeto):
    m = create_backup([projeto / "dados.txt"], projeto, projeto / "b", now=NOW)
    monkeypatch.setenv(PASS_ENV, "senha-errada")
    with pytest.raises(ValueError):
        verify_restore(projeto / "b" / m["file"], projeto, projeto / "r")


def test_restore_recusa_overwrite(tmp_path, senha, projeto):
    m = create_backup([projeto / "dados.txt"], projeto, projeto / "b", now=NOW)
    dest = projeto / "restore"
    dest.mkdir()
    (dest / "dados.txt").write_text("existente", encoding="utf-8")
    with pytest.raises(ValueError):
        verify_restore(projeto / "b" / m["file"], projeto, dest)


def test_supervisor_backoff_e_latch():
    falhas = {"n": 0}
    def work():
        falhas["n"] += 1
        raise RuntimeError("falha com dados internos que não vazam")
    sup = Supervisor(work, max_restarts=3, base_s=10.0, max_s=600.0)
    assert sup.tick(NOW) == "backing_off" and sup.state.next_retry_at == NOW + 10
    assert sup.tick(NOW + 5) == "backing_off"
    assert sup.tick(NOW + 10) == "backing_off" and sup.state.next_retry_at == NOW + 30
    assert sup.tick(NOW + 30) == "latched"
    assert sup.tick(NOW + 9999) == "latched"
    assert falhas["n"] == 3
    assert sup.state.last_error == "RuntimeError"


def test_supervisor_sucesso_reseta():
    sup = Supervisor(lambda: None)
    assert sup.tick(NOW) == "running" and sup.state.restarts == 0
    with pytest.raises(ValueError):
        sup.tick(float("nan"))


def test_health_alert_cooldown_transicao_e_enum():
    a = HealthAlerter(cooldown_s=1800.0)
    alerta = a.prepare("bridge_stale", "stale", NOW)
    assert alerta and alerta["sent"] is False
    assert a.prepare("bridge_stale", "stale", NOW + 60) is None
    assert a.prepare("bridge_stale", "disconnected", NOW + 60) is not None
    assert a.prepare("bridge_stale", "disconnected", NOW + 1900) is not None
    with pytest.raises(ValueError):
        a.prepare("place_order_failed", "down", NOW)  # tipo fora da allowlist
    with pytest.raises(ValueError):
        a.prepare("engine_down", "texto arbitrário que poderia vazar", NOW)
    with pytest.raises(ValueError):
        a.prepare("engine_down", "down", float("nan"))


def test_basenames_em_dirs_diferentes_nao_colidem(tmp_path, senha, projeto):
    (projeto / "a").mkdir()
    (projeto / "b").mkdir()
    (projeto / "a" / "dados.csv").write_text("1,2", encoding="utf-8")
    (projeto / "b" / "dados.csv").write_text("3,4", encoding="utf-8")
    m = create_backup([projeto / "a" / "dados.csv", projeto / "b" / "dados.csv"],
                      projeto, projeto / "bk", now=NOW)
    r = verify_restore(projeto / "bk" / m["file"], projeto, projeto / "r")
    assert "a/dados.csv" in r["restored"] and "b/dados.csv" in r["restored"]


def test_tipos_e_nomes_sensiveis_bloqueados(tmp_path, senha, projeto):
    (projeto / ".env.foo").write_text("X=1", encoding="utf-8")
    (projeto / "minha_api_key.txt").write_text("x", encoding="utf-8")
    (projeto / "script.py").write_text("print(1)", encoding="utf-8")
    for nome in (".env.foo", "minha_api_key.txt", "script.py"):
        with pytest.raises(ValueError):
            create_backup([projeto / nome], projeto, projeto / "bk2", now=NOW)


def test_sqlite_suffix_e_header(tmp_path, senha, projeto):
    conn = sqlite3.connect(str(projeto / "dados.sqlite"))
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.commit()
    conn.close()
    m = create_backup([projeto / "dados.sqlite"], projeto, projeto / "bk3", now=NOW)
    r = verify_restore(projeto / "bk3" / m["file"], projeto, projeto / "r3")
    assert "dados.sqlite" in r["restored"]
    conn = sqlite3.connect(str(projeto / "r3" / "dados.sqlite"))
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()


def test_senha_curta_rejeitada(tmp_path, monkeypatch, projeto):
    monkeypatch.setenv(PASS_ENV, "curta")
    with pytest.raises(ValueError):
        create_backup([projeto / "dados.txt"], projeto, projeto / "b", now=NOW)


def test_symlink_em_pai_recusado(tmp_path, senha, projeto):
    real = tmp_path / "real"
    real.mkdir()
    link = projeto / "link"
    os.symlink(str(real), str(link))
    (real / "d.csv").write_text("1", encoding="utf-8")
    with pytest.raises(ValueError):
        create_backup([link / "d.csv"], projeto, projeto / "bk4", now=NOW)
