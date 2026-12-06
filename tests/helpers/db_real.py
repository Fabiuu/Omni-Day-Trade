"""Unica fonte de schema pros testes."""

import re
import sqlite3
from pathlib import Path

import pytest

_RAIZ = Path(__file__).resolve().parents[2]


def abre_db_real(caminho=":memory:", **kw):
    con = sqlite3.connect(caminho, **kw)
    for nome in ("schema.sql", "schema_intents.sql"):
        p = _RAIZ / "engine" / "storage" / nome
        con.executescript(p.read_text(encoding="utf-8"))
    return con


def _checar_colunas(fonte, conn):
    ignoradas = {'COUNT', 'COALESCE', 'ON', 'CONFLICT', 'DO', 'UPDATE', 'SET', 'VALUES'}
    encontradas = set()
    padroes = (
        r"SELECT\s+(.*?)\s+FROM\s+(\w+)(?:\s+WHERE\s+(\w+)\s*=\s*\?)?",
        r"INSERT\s+INTO\s+(\w+)\s*\((.*?)\)",
        r"UPDATE\s+(\w+)\s+SET\s+(.*?)(?:\s+WHERE\s+(\w+)\s*=\s*\?)?(?:['\"]|$)",
        r"DELETE\s+FROM\s+(\w+)\s+WHERE\s+(\w+)\s*=\s*\?",
    )
    for literal in re.findall(r"(['\"])(.*?)(?<!\\)\1", fonte, re.DOTALL):
        sql = literal[1]
        for i, match in enumerate(re.finditer(padroes[0], sql, re.IGNORECASE)):
            table, columns, where = match.group(2), match.group(1), match.group(3)
            encontradas.add(table.lower())
            for col in columns.split(','):
                name = col.strip().split('.')[-1].split()[-1]
                if name.upper() not in ignoradas and name.isidentifier() and '(' not in name:
                    encontradas.add((table.lower(), name.lower()))
            if where: encontradas.add((table.lower(), where.lower()))
        for match in re.finditer(padroes[1], sql, re.IGNORECASE):
            table, columns = match.groups(); encontradas.add(table.lower())
            encontradas.update((table.lower(), col.strip().lower()) for col in columns.split(','))
        for match in re.finditer(padroes[2], sql, re.IGNORECASE):
            table, assignments, where = match.groups(); encontradas.add(table.lower())
            for assignment in assignments.split(','):
                col = assignment.split('=', 1)[0].strip()
                if re.fullmatch(r'\w+', col): encontradas.add((table.lower(), col.lower()))
            if where: encontradas.add((table.lower(), where.lower()))
        for match in re.finditer(padroes[3], sql, re.IGNORECASE):
            table, col = match.groups(); encontradas.add(table.lower()); encontradas.add((table.lower(), col.lower()))
    tabelas = {item for item in encontradas if isinstance(item, str)}
    faltantes = []
    for table, column in (item for item in encontradas if isinstance(item, tuple)):
        existentes = {row[1].lower() for row in conn.execute(f'PRAGMA table_info({table})')}
        if column not in existentes: faltantes.append((table, column))
    return encontradas, faltantes


def _seed(c, key, state, created, profit=None, epoch=None, contract_id=None, ask=1):
    c.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'p',?,?,?,?,?,?,?,?)",
        (key, 'eur', ask, created, state, contract_id, profit, epoch,
         'digest' if profit is not None else None, 'won' if profit is not None else None),
    )


@pytest.fixture
def conn(tmp_path):
    c = abre_db_real(tmp_path / 'intent.sqlite', isolation_level=None)
    c.execute('CREATE ' + 'TABLE contract_stake(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL)')
    c.execute("INSERT INTO decisions(id,signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(1,1,'call',0.8,60,1,1,'[]')")
    c.execute("INSERT INTO signals(id,symbol,epoch,regime,indicators) VALUES(1,'frxEURUSD',1,'test','{}')")
    yield c
    c.close()
