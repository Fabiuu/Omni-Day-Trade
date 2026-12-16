"""10 bugs de qualidade, tema migracao do banco (offline).

7. connect() aplicava schema/cut_epoch ANTES de checar user_version e do
   backup: banco de versao mais nova era escrito apesar do fail-closed, e
   o backup nao era do estado pre-migracao.
8. aplica_migracoes commitava a transacao aberta do chamador e podava
   backups antigos antes de a migracao confirmar.
"""
import sqlite3

import pytest

from engine.storage import migracoes
from engine.storage.db import connect
from engine.storage.migracoes import MigracaoErro, aplica_migracoes, versao_atual


def _tabelas(path):
    c = sqlite3.connect(str(path))
    try:
        return {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


def test_connect_versao_nova_nao_escreve_nada(tmp_path):
    db = tmp_path / "omni.db"
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE legado (x)")
    c.execute(f"PRAGMA user_version = {versao_atual() + 5}")
    c.commit()
    c.close()
    with pytest.raises(MigracaoErro):
        connect(str(db))
    assert _tabelas(db) == {"legado"}  # schema nao foi aplicado
    assert not list(tmp_path.rglob("*.bak"))


def test_connect_backup_e_pre_schema(tmp_path):
    db = tmp_path / "omni.db"
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE signals (id INTEGER PRIMARY KEY, symbol TEXT,"
              " epoch INTEGER, regime TEXT, indicators TEXT)")
    c.execute("CREATE TABLE votes (id INTEGER PRIMARY KEY, signal_id INTEGER,"
              " agent_name TEXT, approve INTEGER, confidence REAL, rationale TEXT)")
    c.execute("CREATE TABLE decisions (id INTEGER PRIMARY KEY, signal_id INTEGER,"
              " direction TEXT, payout REAL, duration_s INTEGER, approved INTEGER,"
              " stake REAL, reasons TEXT)")
    c.commit()
    c.close()
    connect(str(db)).close()
    baks = list((tmp_path / "backups").glob("omni.db.v0-*.bak"))
    assert len(baks) == 1
    # backup do estado original: sem tabelas que o schema criaria depois
    assert _tabelas(baks[0]) == {"signals", "votes", "decisions"}


def test_aplica_recusa_transacao_do_chamador_sem_commitar(tmp_path):
    db = tmp_path / "omni.db"
    connect(str(db)).close()
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA user_version = 0")
    conn.commit()
    conn.execute("INSERT INTO journal (ts, kind, payload) VALUES (1, 'x', '{}')")
    assert conn.in_transaction
    with pytest.raises(MigracaoErro):
        aplica_migracoes(conn, str(db), backup=False)
    conn.rollback()  # rollback do chamador ainda desfaz: nada foi commitado
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
    conn.close()


def test_falha_na_migracao_nao_poda_backups_antigos(tmp_path, monkeypatch):
    db = tmp_path / "omni.db"
    connect(str(db)).close()
    pasta = tmp_path / "backups"
    pasta.mkdir(exist_ok=True)
    antigos = []
    for i in range(6):
        f = pasta / f"omni.db.v0-{i}.bak"
        f.write_bytes(b"antigo")
        antigos.append(f)
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA user_version = 0")
    conn.commit()

    def quebra(c):
        raise RuntimeError("falha no meio")

    monkeypatch.setattr(migracoes, "MIGRACOES", [(1, quebra)])
    with pytest.raises(RuntimeError):
        aplica_migracoes(conn, str(db), backup=True)
    conn.close()
    assert all(f.exists() for f in antigos)  # poda so apos confirmar


def test_user_version_negativo_e_recusado(tmp_path):
    db = tmp_path / "omni.db"
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE legado (x)")
    c.execute("PRAGMA user_version = -1")
    c.commit()
    c.close()
    with pytest.raises(MigracaoErro):
        connect(str(db))
    assert _tabelas(db) == {"legado"}
