import sqlite3  # noqa: F401

import pytest

from test_invalid_settlement_cura import conn, _seed  # noqa: F401
from engine.execution.buy_latch import RearmEvidence
from test_forex_session_net_risk import risk
from test_buy_latch_durable import _ro_result, _unknown_intent_with_latch
from test_buy_port_offline import run  # noqa: F401


PAIRS = {'frxEURUSD': 'eur', 'frxGBPUSD': 'gbp', 'frxUSDJPY': 'jpy'}


def _seed(c, key, state, created, profit=None, epoch=None, contract_id=None, ask=1):
    c.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'p',?,?,?,?,?,?,?,?)",
        (key, 'eur', ask, created, state, contract_id, profit, epoch,
         'digest' if profit is not None else None, 'won' if profit is not None else None),
    )


def _project(c):
    return risk().forex_intent_exposure(c, pair_scopes=PAIRS, session_start_ms=1000, day_start_ms=1000)


def test_zumbi_fora_da_janela_nao_bloqueia_a_projecao(conn):
    _seed(conn, 'zumbi', 'settled', 500)
    _seed(conn, 'valida', 'settled', 2000, '2', 3)
    _seed(conn, 'ativa', 'intent', 2000)
    conn.execute('BEGIN IMMEDIATE')
    try:
        result = _project(conn)
    except Exception as e:
        assert False, f'erro real: {e!r}'
    assert result == dict(net_pnl_usd='2', reserved_usd=1, active_pairs=('frxEURUSD',))


def test_zumbi_dentro_da_janela_continua_fail_closed(conn):
    _seed(conn, 'zumbi', 'settled', 2000)
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(ValueError):
        _project(conn)


def test_rearm_real_nao_deixa_linha_settled_sem_trio(tmp_path):
    port, s, t, c, key = _unknown_intent_with_latch(tmp_path)
    port.rearm_durable(RearmEvidence(key, 555, _ro_result(s, 555)))
    linha = c.execute(
        'SELECT state, settle_profit, settle_epoch, settle_digest, settle_status FROM order_intents WHERE idempotency_key=?',
        (key,),
    ).fetchone()
    assert linha[0] != 'settled' or all(value is not None for value in linha[1:]), f'linha apos rearm: {linha!r}'


def test_zumbi_fora_da_janela_fica_visivel(conn):
    _seed(conn, 'zumbi', 'settled', 500, contract_id=777)
    _seed(conn, 'valida', 'settled', 2000, '2', 3)
    _seed(conn, 'ativa', 'intent', 2000)
    conn.execute('BEGIN IMMEDIATE')
    result = _project(conn)
    assert result == dict(net_pnl_usd='2', reserved_usd=1, active_pairs=('frxEURUSD',), fora_janela_invalidos=(777,)), f'valor real: {result!r}'


def test_zumbi_de_2_min_dentro_da_janela_com_contract_id_nao_bloqueia(conn):
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    _seed(conn, 'valida', 'settled', 2000, '2', 3)
    _seed(conn, 'ativa', 'intent', 2000)
    conn.execute('BEGIN IMMEDIATE')
    result = _project(conn)
    assert result['reserved_usd'] == 1, f'valor real: {result!r}'
    assert result['sem_prova'] == (555,), f'valor real: {result!r}'
    assert result['net_pnl_usd'] == '1', f'valor real: {result!r}'


def test_sem_prova_conta_perda_do_buy_price(conn):
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555, ask=1)
    conn.execute('BEGIN IMMEDIATE')
    result = _project(conn)
    assert result['net_pnl_usd'] == '-1', f'valor real: {result!r}'
    assert result['reserved_usd'] == 0, f'valor real: {result!r}'
    assert result['sem_prova'] == (555,), f'valor real: {result!r}'


def test_zumbi_sem_contract_id_dentro_da_janela_fail_closed(conn):
    _seed(conn, 'zumbi', 'settled', 2000)
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(ValueError):
        _project(conn)
