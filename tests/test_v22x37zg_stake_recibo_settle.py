"""v22x37zg: recibo e liquidacao recebem o stake real (default 1 identico)."""
import json
from decimal import Decimal

import pytest

from engine.data.deriv_demo_reconciliation import (
    parse_demo_buy_receipt, parse_demo_profit_table,
    parse_demo_poc_settlement, DemoSettlementEvidence)
from engine.application import forex_demo_dispatch_ledger as led
from tests.helpers.db_real import abre_db_real

REF = 'dot-' + 'a' * 32
RES = 1800000000000
NOW = RES + 910000
CID = 901
STAKES = ['1', '3.5', '0.35']


def _buy(price, bp, **ch):
    o = dict(req_id=3, msg_type='buy', buy=dict(contract_id=CID, buy_price=bp),
             echo_req=dict(buy='fx', price=price, req_id=3))
    o.update(ch)
    return json.dumps(o)


def _pt(buy, sell, rows=None):
    row = dict(contract_id=CID, transaction_id=702, buy_price=buy,
               sell_price=sell, purchase_time=RES // 1000,
               sell_time=RES // 1000 + 900)
    rows = [row] if rows is None else rows
    return json.dumps(dict(req_id=5, msg_type='profit_table',
                           profit_table=dict(count=len(rows),
                                             transactions=rows)))


def _poc(buy, sell, status='won'):
    return json.dumps(dict(req_id=6, msg_type='proposal_open_contract',
        proposal_open_contract=dict(contract_id=CID, status=status, is_sold=1,
            buy_price=buy, sell_price=sell, purchase_time=RES // 1000,
            sell_time=RES // 1000 + 900, transaction_ids=dict(sell=703))))


def _kw(**k):
    d = dict(request_id=5, contract_id=CID, account_ref=REF,
             reserved_ms=RES, observed_ms=NOW)
    d.update(k)
    return d


@pytest.mark.parametrize('s', STAKES)
def test_recibo_com_stake(s):
    f = float(s)
    r = parse_demo_buy_receipt(_buy(f, f), request_id=3, proposal_id='fx',
                               account_ref=REF, stake=s)
    assert r.buy_price == Decimal(s)


def test_recibo_default_exige_1_como_antes():
    assert parse_demo_buy_receipt(_buy(1, 1), request_id=3,
        proposal_id='fx', account_ref=REF).buy_price == Decimal(1)
    with pytest.raises(ValueError):
        parse_demo_buy_receipt(_buy(3.5, 3.5), request_id=3,
                               proposal_id='fx', account_ref=REF)


@pytest.mark.parametrize('s', ['3.5', '0.35'])
def test_recibo_stake_divergente_recusado(s):
    f = float(s)
    for price, bp in ((1, 1), (f, 1), (1, f), (f * 2, f * 2), (f, f * 2)):
        with pytest.raises(ValueError):
            parse_demo_buy_receipt(_buy(price, bp), request_id=3,
                proposal_id='fx', account_ref=REF, stake=s)


@pytest.mark.parametrize('s', ['0', '-1', 'abc', '1.234', '1e3', '1000000',
                               True, float('nan')])
def test_stake_invalido_recusado(s):
    with pytest.raises(ValueError):
        parse_demo_buy_receipt(_buy(1, 1), request_id=3, proposal_id='fx',
                               account_ref=REF, stake=s)


@pytest.mark.parametrize('s', STAKES)
@pytest.mark.parametrize('fonte', ['pt', 'poc'])
def test_liquidacao_win_loss_tie(s, fonte):
    st = Decimal(s)
    for sell, status, profit in ((st * Decimal('1.8'), 'WIN', st * Decimal('0.8')),
                                 (Decimal(0), 'LOSS', -st),
                                 (st, 'TIE', Decimal(0))):
        if fonte == 'pt':
            ev = parse_demo_profit_table(_pt(str(st), str(sell)), **_kw(stake=s))
        else:
            ps = 'won' if status == 'WIN' else 'lost' if status == 'LOSS' else 'sold'
            ev = parse_demo_poc_settlement(_poc(str(st), str(sell), ps),
                                           **_kw(request_id=6, stake=s))
        assert type(ev) is DemoSettlementEvidence
        assert ev.status == status and ev.profit == profit and ev.buy_price == st


@pytest.mark.parametrize('s', ['3.5', '0.35'])
def test_liquidacao_recusa_stake_errado_e_perda_acima_do_stake(s):
    st = Decimal(s)
    with pytest.raises(ValueError):
        parse_demo_profit_table(_pt('1', '0'), **_kw(stake=s))
    with pytest.raises(ValueError):
        parse_demo_profit_table(_pt(str(st), '-0.01'), **_kw(stake=s))
    with pytest.raises(ValueError):
        parse_demo_poc_settlement(_poc(str(st * 2), '0', 'lost'),
                                  **_kw(request_id=6, stake=s))
    # sem stake (legado) o buy_price != 1 continua recusado
    with pytest.raises(ValueError):
        parse_demo_profit_table(_pt(str(st), '0'), **_kw())


def test_linha_duplicada_continua_recusada_com_stake():
    row = dict(contract_id=CID, transaction_id=702, buy_price='3.5',
               sell_price='0', purchase_time=RES // 1000,
               sell_time=RES // 1000 + 900)
    with pytest.raises(ValueError):
        parse_demo_profit_table(_pt('3.5', '0', rows=[row, dict(row)]),
                                **_kw(stake='3.5'))


def test_fora_de_ordem_outro_contrato_antes_e_ignorado():
    outro = dict(contract_id=CID + 1, transaction_id=1, buy_price='1',
                 sell_price='1.9', purchase_time=RES // 1000,
                 sell_time=RES // 1000 + 900)
    row = dict(contract_id=CID, transaction_id=702, buy_price='0.35',
               sell_price='0', purchase_time=RES // 1000,
               sell_time=RES // 1000 + 900)
    ev = parse_demo_profit_table(_pt('', '', rows=[outro, row]),
                                 **_kw(stake='0.35'))
    assert ev.profit == Decimal('-0.35')
    ev2 = parse_demo_profit_table(_pt('', '', rows=[row, outro]),
                                  **_kw(stake='0.35'))
    assert ev2 == ev


def test_poc_fora_de_ordem_pendente_antes_da_venda():
    raw = json.dumps(dict(req_id=6, msg_type='proposal_open_contract',
        proposal_open_contract=dict(contract_id=CID, status='open', is_sold=0)))
    r = parse_demo_poc_settlement(raw, **_kw(request_id=6, stake='3.5'))
    assert r['status'] == 'pending_settlement'


# ---- ledger: stake por contrato -------------------------------------
def _conn():
    c = abre_db_real()
    return c


def test_stake_kw_default_e_legado():
    c = _conn()
    assert led.stake_kw(c, CID) == {}          # tabela ausente
    c.execute('CREATE TABLE contract_stake(contract_id INTEGER PRIMARY KEY,'
              'stake TEXT NOT NULL)')
    assert led.stake_kw(c, CID) == {}          # contrato sem linha
    c.execute("INSERT INTO contract_stake VALUES(?,?)", (CID, '1'))
    assert led.stake_kw(c, CID) == {}          # stake 1 = default
    c.execute("INSERT INTO contract_stake VALUES(?,?)", (CID + 1, '3.5'))
    assert led.stake_kw(c, CID + 1) == {'stake': Decimal('3.5')}
    c.execute("INSERT INTO contract_stake VALUES(?,?)", (CID + 2, 'lixo'))
    with pytest.raises(Exception):
        led.stake_kw(c, CID + 2)               # invalido propaga: nunca vira 1
