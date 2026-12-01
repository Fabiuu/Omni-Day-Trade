# f9 (decisão registrada, autorizado e verificado na fonte): CHECK
# (conta IN ('DEMO','REAL')) em signals/votes/decisions — banco NOVO
# (schema.sql) e banco ANTIGO migrado (migra_conta_v22n via ADD COLUMN)
# rejeitam conta invalida e aceitam DEMO/REAL; backfill DEMO intacto.
import sqlite3

import pytest

from engine.storage.db import connect


def _tabelas(conn):
    return ('signals', 'votes', 'decisions')


def test_banco_novo_check_conta(tmp_path):
    conn = connect(str(tmp_path / 'novo.sqlite'))
    for tabela in _tabelas(conn):
        ddl = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name=?", (tabela,)
        ).fetchone()[0]
        assert "CHECK (conta IN ('DEMO','REAL'))" in ddl, tabela
    conn.close()


def test_banco_antigo_migrado_check_conta(tmp_path):
    db = tmp_path / 'antigo.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript('''
CREATE TABLE signals(id INTEGER PRIMARY KEY, symbol TEXT);
CREATE TABLE votes(id INTEGER PRIMARY KEY, signal_id INTEGER);
CREATE TABLE decisions(id INTEGER PRIMARY KEY, signal_id INTEGER);
INSERT INTO signals(symbol) VALUES('R_100');''')
    conn.commit()
    conn.close()
    conn = connect(str(db))
    for tabela in _tabelas(conn):
        ddl = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name=?", (tabela,)
        ).fetchone()[0]
        assert "CHECK (conta IN ('DEMO','REAL'))" in ddl, tabela
    # backfill DEMO intacto
    assert conn.execute('SELECT conta FROM signals').fetchone()[0] == 'DEMO'
    # conta invalida rejeitada nas 3 tabelas
    for tabela in _tabelas(conn):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                'INSERT INTO ' + tabela + '(conta) VALUES(?)', ('X',))
            conn.commit()
        conn.rollback()
    # DEMO e REAL aceitos
    for tabela in _tabelas(conn):
        for valor in ('DEMO', 'REAL'):
            conn.execute(
                'INSERT INTO ' + tabela + '(conta) VALUES(?)', (valor,))
    conn.commit()
    conn.close()
