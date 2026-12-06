import socket as std_socket
from decimal import Decimal

import pytest

import test_driver_v22d_acceptance as acc


async def _reserved_235(tmp_path):
    from engine.application.forex_demo_reservation import prepare_demo_reservation
    from engine.application.forex_demo_dispatch_ledger import snapshot_reserved_demo_intent
    from engine.risk.forex_persistent_session import load_or_create_risk_context
    from test_forex_demo_reservation import setup
    from test_forex_persistent_reservation import persistent
    from test_forex_decision_evidence import NOW

    _args, con, _h, port, kwargs = setup(tmp_path)
    kwargs = persistent(kwargs)
    await port.connect_and_verify()
    await prepare_demo_reservation(**kwargs)
    await port.close()
    scope, proposal = con.execute('SELECT scope,proposal_id FROM order_intents').fetchone()
    ref = scope.split(':forex:')[0]
    scopes = {p: ref + ':forex:' + p for p in ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')}
    ctx = load_or_create_risk_context(con, pair_scopes=scopes, now_ms=NOW)
    con.execute('UPDATE decisions SET stake=2.35 WHERE id=1')
    con.execute('UPDATE order_intents SET ask_price=2.35 WHERE decision_id=1')
    row = con.execute('SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,d.duration_s,d.approved,d.stake FROM decisions d JOIN signals s ON s.id=d.signal_id WHERE d.id=1').fetchone()
    binding = snapshot_reserved_demo_intent(
        con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
    return con, ctx, binding, ref


def _risk_235():
    from engine.risk.manager import RiskLimits, RiskManager
    from engine.risk.forex_stake_cfg import ForexCfg

    return RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True, forex_cfg=ForexCfg(Decimal('2.35'), None, None))


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    def deny_network(*args, **kwargs):
        raise AssertionError('offline tests must never connect to a network')

    monkeypatch.setattr(std_socket.socket, 'connect', deny_network)
    monkeypatch.setattr(std_socket.socket, 'connect_ex', deny_network)
    monkeypatch.setattr(std_socket, 'create_connection', deny_network)


def _clock():
    return {'ms': acc.E + 200, 'mono': 164.2}


@pytest.mark.asyncio
async def test_kernel_recusa_stake_do_args_diferente_do_binding(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_wrong_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = Decimal('2')
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_wrong_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        with pytest.raises(ValueError, match='stake_mismatch_binding'):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_aceita_stake_do_args_igual_ao_binding(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_binding_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = Decimal('1')
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_binding_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_normaliza_stake_do_args_antes_de_comparar(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_string_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = '1.00'
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_string_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_recusa_stake_invalido_do_args(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_invalid_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = 'abc'
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_invalid_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        with pytest.raises(ValueError, match='invalid_stake'):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_sem_stake_no_args_usa_o_do_binding(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_without_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result.pop('stake_usd')
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_without_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_aceita_stake_float_igual_ao_binding(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_float_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = 1.0
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_float_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_aceita_stake_float_235_com_binding_235(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_float_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = 2.35
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_float_stake)
    monkeypatch.setattr(acc, 'reserved', _reserved_235)
    monkeypatch.setattr(acc, 'risk', _risk_235)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()
