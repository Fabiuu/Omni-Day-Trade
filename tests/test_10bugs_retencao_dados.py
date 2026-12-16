"""10 bugs de qualidade, tema retencao de dados (offline).

9. cleanup_ticks contava antes e apagava depois (divergia sob escrita
   concorrente) e commitava a transacao aberta do chamador.
10. days_to_keep aceitava bool/float/str: True valia 1 dia e apagava
    quase todos os ticks.
"""
import sqlite3
import time

import pytest

from engine.jobs.retencao import cleanup_ticks


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE ticks (symbol TEXT, epoch INTEGER, quote REAL,"
        " pip_size REAL, received_ms INTEGER)")
    return conn


def _seed(conn, epochs):
    conn.executemany(
        "INSERT INTO ticks VALUES ('R_100', ?, 1.0, 0.001, 0)",
        [(e,) for e in epochs])
    conn.commit()


@pytest.mark.parametrize("bad", [True, False, 1.5, "14", None, 0, -1, 3651])
def test_days_to_keep_invalido_nao_apaga_nada(bad):
    conn = _conn()
    now = int(time.time())
    _seed(conn, [now - 2 * 86400, now - 40 * 86400])
    with pytest.raises(ValueError):
        cleanup_ticks(conn, days_to_keep=bad)
    assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 2


def test_dry_run_exige_bool():
    conn = _conn()
    with pytest.raises(ValueError):
        cleanup_ticks(conn, days_to_keep=14, dry_run="sim")


def test_cleanup_nao_commita_transacao_do_chamador():
    conn = _conn()
    now = int(time.time())
    _seed(conn, [now - 40 * 86400])
    conn.execute("INSERT INTO ticks VALUES ('R_100', ?, 1.0, 0.001, 0)", (now,))
    assert conn.in_transaction
    result = cleanup_ticks(conn, days_to_keep=14)
    assert result.deleted_ticks == 1
    assert conn.in_transaction  # trabalho do chamador continua aberto
    conn.rollback()  # desfaz o insert do chamador E o delete (mesma tx)
    epochs = [r[0] for r in conn.execute("SELECT epoch FROM ticks")]
    assert epochs == [now - 40 * 86400]


def test_contagem_e_a_do_delete_real_sem_row_factory():
    conn = _conn()  # sem row_factory: tuplas (antes quebrava em r["symbol"])
    now = int(time.time())
    _seed(conn, [now - 40 * 86400, now - 41 * 86400, now])
    result = cleanup_ticks(conn, days_to_keep=14)
    assert result.deleted_ticks == 2
    assert result.symbols_affected == ["R_100"]
    assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 1
    assert not conn.in_transaction
