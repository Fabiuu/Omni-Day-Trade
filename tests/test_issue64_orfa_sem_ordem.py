"""Issue #64 (B5): orfas sem ordem ('intent'/'unknown', contract_id NULL)
viram 'resolved_no_buy' SOMENTE com prova read-only de exposicao zerada na
corretora — sem derrubar o sistema. Sem prova ou com candidato, nada e
escrito e o HALT fail-closed permanece. Caso real 01/12: a orfa do ciclo
frxEURCAD derrubou o motor via audit sujo -> HALT."""
import sqlite3
import time
from pathlib import Path

from scripts.aceite_1_live_demo import _resolve_orfas_sem_ordem
from engine.risk.forex_persistent_session import load_or_create_risk_context

SYMBOL_A = 'frxEURCAD'
SYMBOL_B = 'frxUSDJPY'
ACCOUNT = 'dot-' + 'cd' * 16
SCOPE_A = ACCOUNT + ':forex:' + SYMBOL_A
SCOPE_B = ACCOUNT + ':forex:' + SYMBOL_B
SCOPES = {SYMBOL_A: SCOPE_A, SYMBOL_B: SCOPE_B}
FOREX = frozenset({SYMBOL_A})
EPOCH = 1796132640
_STORAGE = Path(__file__).resolve().parents[1] / 'engine' / 'storage'
PROVA_ZERADA = {'candidatos_portfolio': 0, 'candidatos_profit_table': 0}


def _setup(tmp_path):
    conn = sqlite3.connect(tmp_path / 'omni.sqlite', isolation_level=None)
    conn.executescript((_STORAGE / 'schema.sql').read_text())
    conn.executescript((_STORAGE / 'schema_intents.sql').read_text())
    now_ms = int(time.time() * 1000)
    for i, sym in ((1, SYMBOL_A), (2, SYMBOL_B)):
        conn.execute(
            "INSERT INTO signals(id,symbol,epoch,regime,indicators,conta)"
            " VALUES(?,?,?,?,'{}','DEMO')", (i, sym, EPOCH, 'range'))
        conn.execute(
            "INSERT INTO decisions(id,signal_id,direction,payout,duration_s,"
            "approved,stake,reasons,conta)"
            " VALUES(?,?,'CALL',1,900,1,1,'[]','DEMO')", (i, i))
    load_or_create_risk_context(conn, pair_scopes=SCOPES, now_ms=now_ms,
                                forex_symbols=FOREX)
    for sufixo, estado, did, scope in (
            ('a', 'intent', 1, SCOPE_A), ('b', 'unknown', 2, SCOPE_B)):
        conn.execute(
            "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
            "proposal_id,ask_price,created_ms,state)"
            " VALUES(?,?,?,?,?,?,'" + estado + "')",
            (scope + ':decision:' + str(did), scope, did,
             'prop_' + sufixo, 1, now_ms))
    return conn, now_ms


def _estados(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT state FROM order_intents").fetchall())


def test_orfas_resolvidas_com_prova_zerada(tmp_path):
    conn, now_ms = _setup(tmp_path)
    res = _resolve_orfas_sem_ordem(
        conn, now_ms=now_ms, prova=PROVA_ZERADA,
        pair_scopes=SCOPES, forex_symbols=FOREX)
    assert [r['result'] for r in res] == ['settled', 'settled'], res
    assert _estados(conn) == ['resolved_no_buy', 'resolved_no_buy'], \
        f"orfas devem virar resolved_no_buy: {_estados(conn)}"
    conn.close()


def test_sem_prova_nada_escrito(tmp_path):
    conn, now_ms = _setup(tmp_path)
    res = _resolve_orfas_sem_ordem(
        conn, now_ms=now_ms, prova=None,
        pair_scopes=SCOPES, forex_symbols=FOREX)
    assert [r['result'] for r in res] == ['manual_review_unknown'] * 2, res
    assert _estados(conn) == ['intent', 'unknown'], \
        f"sem prova, NADA pode ser escrito: {_estados(conn)}"
    conn.close()


def test_candidato_na_corretora_nada_escrito(tmp_path):
    conn, now_ms = _setup(tmp_path)
    prova = {'candidatos_portfolio': 1, 'candidatos_profit_table': 0}
    res = _resolve_orfas_sem_ordem(
        conn, now_ms=now_ms, prova=prova,
        pair_scopes=SCOPES, forex_symbols=FOREX)
    assert [r['result'] for r in res] == ['manual_review_unknown'] * 2, res
    assert _estados(conn) == ['intent', 'unknown'], \
        f"com candidato, NADA pode ser escrito: {_estados(conn)}"
    conn.close()
