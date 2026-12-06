from decimal import Decimal

import pytest

from engine.execution.executor import Executor, scope_for
from engine.risk.forex_stake_cfg import ForexCfg
from engine.risk.manager import RiskLimits, RiskManager
from test_09_executor import setup_db
from test_forex_executor_scope import ForexFake, START


async def _executor(tmp_path, monkeypatch, ask_price, forex_cfg):
    conn, decision, _ = setup_db(tmp_path)
    decision.candidate.signal.symbol = 'frxEURUSD'
    decision.candidate.duration_s = 900
    decision.stake = 1
    conn.execute('UPDATE signals SET symbol=?', ('frxEURUSD',))
    conn.execute('UPDATE decisions SET duration_s=900,stake=1')
    conn.commit()

    client = ForexFake()
    client.session_provenance = dict(
        origin='deriv_demo_broker', environment='demo', loginid='VRTC9999'
    )
    base = scope_for(client.session_provenance)
    pairs = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
    context = dict(
        risk=RiskManager(RiskLimits(), forex_cfg=forex_cfg,
                         allow_fixture_no_intent_conn=True),
        control_session_id='s',
        pair_scopes={p: base + ':forex:' + p for p in pairs},
        session_start_ms=START * 1000,
    )
    original_call = client.call

    async def proposal_with_ask(request):
        result = await original_call(request)
        if 'proposal' in request:
            result['proposal']['ask_price'] = ask_price
        return result

    client.call = proposal_with_ask
    executor = Executor(client, conn, forex_settlement_context=context)
    monkeypatch.setattr('engine.execution.executor.time.time_ns', lambda: START * 10**9)
    from engine.risk.forex_control import install_control
    from engine.risk.forex_streak import install_streak
    install_control(executor._ic(), 's', START * 1000)
    install_streak(executor._ic(), 's')
    return conn, client, executor, decision


def _count_requests(client, kind):
    return sum(kind in request for request in client.requests)


@pytest.mark.asyncio
async def test_executor_forex_aceita_ask_igual_a_stake_da_cfg(tmp_path, monkeypatch):
    conn, client, executor, decision = await _executor(
        tmp_path, monkeypatch, 2.35, ForexCfg(Decimal('2.35'), None, None)
    )
    try:
        await executor.execute(decision)
        assert _count_requests(client, 'buy') == 1
        assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0] == 1
    finally:
        executor.close()
        conn.close()


@pytest.mark.asyncio
async def test_executor_forex_recusa_ask_diferente_da_stake_da_cfg(tmp_path, monkeypatch):
    conn, client, executor, decision = await _executor(
        tmp_path, monkeypatch, 1, ForexCfg(Decimal('2.35'), None, None)
    )
    try:
        with pytest.raises(ValueError, match='forex_fixed_ask_required'):
            await executor.execute(decision)
        assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0] == 0
        assert _count_requests(client, 'buy') == 0
    finally:
        executor.close()
        conn.close()


@pytest.mark.asyncio
async def test_executor_forex_default_segue_stake_1(tmp_path, monkeypatch):
    conn, client, executor, decision = await _executor(tmp_path, monkeypatch, 1, None)
    try:
        await executor.execute(decision)
        assert _count_requests(client, 'buy') == 1
        assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0] == 1
    finally:
        executor.close()
        conn.close()

    second_db = tmp_path / 'ask-235'
    second_db.mkdir()
    conn, client, executor, decision = await _executor(second_db, monkeypatch, 2.35, None)
    try:
        with pytest.raises(ValueError, match='forex_fixed_ask_required'):
            await executor.execute(decision)
        assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0] == 0
        assert _count_requests(client, 'buy') == 0
    finally:
        executor.close()
        conn.close()
