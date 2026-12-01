"""Allowlist SQL por fase (ensaio caçador fase 0)."""
import sqlite3

import pytest

from engine.ops.sql_allowlist import SqlAllowlist


def _conn(phase):
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    a = SqlAllowlist(phase)
    a.install(conn)
    return conn, a


def _setup_tables(conn):
    conn.execute("BEGIN")
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    conn.execute("COMMIT")


def _denied(fn):
    with pytest.raises(sqlite3.DatabaseError):
        fn()


def test_fase_desconhecida_rejeitada():
    with pytest.raises(ValueError):
        SqlAllowlist("producao")


def test_setup_permite_ddl_e_pragma_nega_insert_e_attach():
    conn, a = _conn("setup")
    _setup_tables(conn)
    conn.execute("PRAGMA foreign_keys = ON")
    _denied(lambda: conn.execute(
        "INSERT INTO candles VALUES ('x',60,1,1,1,1,1)"))
    _denied(lambda: conn.execute("ATTACH ':memory:' AS outra"))
    _denied(lambda: conn.execute("PRAGMA wal_checkpoint"))
    assert len(a.denied) == 3


def test_fixture_so_insert_candles():
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    a = SqlAllowlist("fixture")
    a.install(conn)
    _denied(lambda: conn.execute("CREATE TABLE t (x)"))
    _denied(lambda: conn.execute("INSERT INTO journal VALUES (1,'k','{}')"))
    _denied(lambda: conn.execute("UPDATE candles SET open=1"))
    _denied(lambda: conn.execute("DELETE FROM candles"))
    _denied(lambda: conn.execute("ATTACH ':memory:' AS outra"))
    conn.execute("INSERT INTO candles VALUES ('frxEURUSD',60,100,1,1,1,1)")
    assert conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0] == 1
    assert len(a.denied) == 5


def test_execution_so_select_e_insert_journal():
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    _setup = conn  # cria schema SEM authorizer (fase anterior)
    _setup.execute("BEGIN")
    _setup.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
                   " open REAL, high REAL, low REAL, close REAL)")
    _setup.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    _setup.execute("INSERT INTO candles VALUES ('frxEURUSD',60,100,1,1,1,1)")
    _setup.execute("COMMIT")
    a = SqlAllowlist("execution")
    a.install(conn)
    # permitido: SELECT/READ candles+journal, INSERT journal, tx, savepoint
    assert conn.execute("SELECT MAX(epoch) FROM candles").fetchone()[0] == 100
    conn.execute("SAVEPOINT sp")
    conn.execute("INSERT INTO journal VALUES (1,'k','{}')")
    conn.execute("RELEASE sp")
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 1
    # negado: o resto inteiro
    _denied(lambda: conn.execute("INSERT INTO candles VALUES ('x',60,1,1,1,1,1)"))
    _denied(lambda: conn.execute("UPDATE journal SET kind='z'"))
    _denied(lambda: conn.execute("DELETE FROM journal"))
    _denied(lambda: conn.execute("CREATE TABLE t (x)"))
    _denied(lambda: conn.execute("DROP TABLE candles"))
    _denied(lambda: conn.execute("ATTACH ':memory:' AS outra"))
    _denied(lambda: conn.execute("PRAGMA journal_mode=WAL"))
    _denied(lambda: conn.execute("CREATE INDEX i ON candles(epoch)"))
    _denied(lambda: conn.execute("CREATE TRIGGER tr AFTER INSERT ON candles BEGIN SELECT 1; END"))
    _denied(lambda: conn.execute("CREATE VIEW v AS SELECT 1"))
    _denied(lambda: conn.execute("ALTER TABLE candles ADD COLUMN x INT"))
    assert len(a.denied) == 11
    # log registra action/arg1/arg2
    assert any(d[0] == sqlite3.SQLITE_ATTACH for d in a.denied)


def test_execution_nega_funcao_fora_da_lista():
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    a = SqlAllowlist("execution")
    a.install(conn)
    assert conn.execute("SELECT MAX(epoch) FROM candles").fetchone() == (None,)
    _denied(lambda: conn.execute("SELECT writefile('/tmp/x','y')"))


def test_colunas_fora_do_enumerado_negadas():
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    conn.execute("CREATE TABLE outra (segredo TEXT)")
    conn.execute("INSERT INTO outra VALUES ('x')")
    a = SqlAllowlist("execution")
    a.install(conn)
    _denied(lambda: conn.execute("SELECT segredo FROM outra").fetchall())


def test_journal_kind_guard_record_level():
    from engine.ops.sql_allowlist import JournalKindGuard
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    SqlAllowlist("execution").install(conn)
    guard = JournalKindGuard(conn, ("hunter_scan_receipt", "hunter_observation"))
    # kind como parâmetro
    guard.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
                  (1, "hunter_scan_receipt", "{}"))
    # kind como literal
    guard.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, 'hunter_observation', ?)",
                  (2, "{}"))
    # kind fora da lista: negado em nível de record
    import pytest as _pt
    with _pt.raises(ValueError):
        guard.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
                      (3, "buy_order", "{}"))
    with _pt.raises(ValueError):
        guard.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, 'trade', ?)",
                      (4, "{}"))
    # shape irreconhecível: negado (fechado)
    with _pt.raises(ValueError):
        guard.execute("INSERT INTO journal VALUES (?, ?, ?)", (5, "x", "{}"))
    # SELECTs e tx passam direto
    guard.execute("SAVEPOINT sp")
    assert guard.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 2
    guard.execute("RELEASE sp")
    assert len(guard.denied) == 3


def test_journal_kind_guard_canario_or_replace_e_bypass():
    from engine.ops.sql_allowlist import JournalKindGuard
    import pytest as _pt
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    SqlAllowlist("execution").install(conn)
    guard = JournalKindGuard(conn, ("hunter_scan_receipt", "hunter_observation"))
    # INSERT OR REPLACE: fora das formas fixas
    with _pt.raises(ValueError):
        guard.execute("INSERT OR REPLACE INTO journal (ts, kind, payload)"
                      " VALUES (?, ?, ?)", (1, "hunter_scan_receipt", "{}"))
    # comentário prefixado: não casa a forma fixa
    with _pt.raises(ValueError):
        guard.execute("/* ok */ INSERT INTO journal (ts, kind, payload)"
                      " VALUES (?, ?, ?)", (1, "hunter_scan_receipt", "{}"))
    # kind proibido mesmo na forma fixa (canário original do Dev A)
    with _pt.raises(ValueError):
        guard.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
                      (1, "forbidden", "{}"))
    # múltiplos statements
    with _pt.raises(ValueError):
        guard.execute("SELECT 1; SELECT 2")
    # executescript NÃO existe na API
    with _pt.raises(AttributeError):
        guard.executescript("SELECT 1")
    # forma fixa legítima passa
    guard.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
                  (1, "hunter_scan_receipt", "{}"))
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 1
    assert len(guard.denied) == 4
