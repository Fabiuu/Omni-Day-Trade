"""decisão registrada: unknown NUNCA vira resolved_no_buy por suposicao. Com
ODT_RECONCILIA_UNKNOWN=1 e prova da corretora (portfolio + profit_table,
fixtures, so leitura) resolve com evidencia gravada; sem prova = manual_review.
Default (desligado) identico: nada muda."""
import json
import sqlite3

import pytest

from engine.application.forex_demo_dispatch_ledger import (
    persist_demo_unknown, persist_demo_unknown_resolved_no_buy,
    reconcilia_unknown_opt_in)
from engine.data.deriv_demo_reconciliation import prova_sem_compra
from test_forex_decision_evidence import NOW
from test_forex_demo_dispatch_ledger import reserved
from test_forex_session_net_risk import risk

OBS = NOW + 1000000


def _port(contracts, rid=11):
    return json.dumps(dict(req_id=rid, msg_type='portfolio',
                           echo_req=dict(portfolio=1, req_id=rid),
                           portfolio=dict(contracts=contracts)))


def _pt(rows, rid=12, count=None, reserved_ms=NOW):
    return json.dumps(dict(
        req_id=rid, msg_type='profit_table',
        echo_req=dict(profit_table=1, date_from=reserved_ms // 1000 - 60,
                      limit=500, offset=0, sort='DESC', req_id=rid),
        profit_table=dict(transactions=rows,
                          count=len(rows) if count is None else count)))


def _prova(port, pt, obs=OBS, known=()):
    return prova_sem_compra(port, pt, portfolio_request_id=11,
                            profit_request_id=12, reserved_ms=NOW,
                            observed_ms=obs, known_contract_ids=known)


def test_prova_com_as_duas_leituras_vazias():
    r = _prova(_port([]), _pt([]))
    assert r['status'] == 'no_buy_proven' and r['no_buy_proven'] is True
    assert r['evidence']['candidatos_portfolio'] == 0
    assert len(r['evidence']['portfolio_sha256']) == 64


def test_contrato_fora_da_janela_ou_conhecido_nao_atrapalha():
    velho = dict(contract_id=1, purchase_time=NOW // 1000 - 5000)
    conhecido = dict(contract_id=2)  # sem horario, mas e de outro intent
    r = _prova(_port([velho, conhecido]), _pt([velho]), known=(2,))
    assert r['status'] == 'no_buy_proven'


@pytest.mark.parametrize('port,pt', [
    (_port([dict(contract_id=9, purchase_time=NOW // 1000)]), _pt([])),
    (_port([]), _pt([dict(contract_id=9, purchase_time=NOW // 1000 + 5)])),
    (_port([dict(contract_id=9)]), _pt([])),            # sem horario
    (_port([]), _pt([], count=501)),                    # paginacao
    (_port([], rid=99), _pt([])),                       # correlacao
    (_port([]), json.dumps(dict(error=dict(code='X')))),  # indisponivel
    ('nao-json', _pt([])),
])
def test_qualquer_duvida_e_manual_review(port, pt):
    r = _prova(port, pt)
    assert r['status'] == 'manual_review' and r['no_buy_proven'] is False


def test_leitura_antes_do_prazo_nao_prova():
    assert _prova(_port([]), _pt([]), obs=NOW + 60000)['status'] == \
        'manual_review'


@pytest.mark.asyncio
async def test_resolve_com_prova_e_grava_evidencia(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(),
                         now_ms=NOW)
    r = reconcilia_unknown_opt_in(
        con, binding=binding, context=ctx, now_ms=OBS,
        portfolio_raw=_port([]), portfolio_request_id=11,
        profit_raw=_pt([]), profit_request_id=12,
        env={'ODT_RECONCILIA_UNKNOWN': '1'})
    assert r['status'] == 'resolved_no_buy'
    con.close()
    con = sqlite3.connect(tmp_path / 'local.sqlite', isolation_level=None)
    assert con.execute('SELECT state,contract_id FROM order_intents'
                       ).fetchone() == ('resolved_no_buy', None)
    ev = json.loads(con.execute(
        'SELECT evidence FROM unknown_resolution_evidence').fetchone()[0])
    assert ev['reserved_ms'] == NOW and ev['candidatos_portfolio'] == 0
    con.close()


@pytest.mark.asyncio
async def test_desligado_e_default_nao_toca_nada(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(),
                         now_ms=NOW)
    r = reconcilia_unknown_opt_in(
        con, binding=binding, context=ctx, now_ms=OBS,
        portfolio_raw=_port([]), portfolio_request_id=11,
        profit_raw=_pt([]), profit_request_id=12, env={})
    assert r == dict(status='desligado')
    assert con.execute('SELECT state FROM order_intents').fetchone()[0] == \
        'unknown'
    con.close()


@pytest.mark.asyncio
async def test_sem_prova_segue_unknown_manual_review(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(),
                         now_ms=NOW)
    r = reconcilia_unknown_opt_in(
        con, binding=binding, context=ctx, now_ms=OBS,
        portfolio_raw=_port([dict(contract_id=9, purchase_time=NOW // 1000)]),
        portfolio_request_id=11, profit_raw=_pt([]), profit_request_id=12,
        env={'ODT_RECONCILIA_UNKNOWN': '1'})
    assert r['status'] == 'manual_review'
    assert con.execute('SELECT state FROM order_intents').fetchone()[0] == \
        'unknown'
    con.close()


@pytest.mark.asyncio
async def test_persist_exige_prova_e_so_parte_de_unknown(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    boa = _prova(_port([]), _pt([]))
    # intent ainda 'intent' (nao unknown): recusa mesmo com prova
    with pytest.raises(ValueError, match='requires_exact_unknown'):
        persist_demo_unknown_resolved_no_buy(
            con, binding=binding, context=ctx, now_ms=OBS, proof=boa)
    persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(),
                         now_ms=NOW)
    for ruim in (None, dict(status='manual_review'),
                 dict(status='no_buy_proven', no_buy_proven=True),
                 dict(boa, evidence=dict(boa['evidence'], reserved_ms=1))):
        with pytest.raises(ValueError, match='no_buy_proof_required'):
            persist_demo_unknown_resolved_no_buy(
                con, binding=binding, context=ctx, now_ms=OBS, proof=ruim)
    assert con.execute('SELECT state FROM order_intents').fetchone()[0] == \
        'unknown'
    con.close()
