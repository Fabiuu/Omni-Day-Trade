import builtins,json
from types import SimpleNamespace
from unittest.mock import Mock,AsyncMock
from decimal import Decimal
import pytest
from engine.orchestrator import Orchestrator
from test_forex_vote_stages import setup
from test_directional_selection import S


def enabled():
    orch,client,contexts=setup(forex_stake_usd=Decimal('1'))
    orch.conn.execute("CREATE TABLE journal(ts,kind,payload)")
    orch.forex_directional_enabled=True;orch.duration_s=900;orch.symbols=['frxEURUSD'];orch.allowed_symbols=frozenset(['frxEURUSD'])
    candidate=SimpleNamespace(signal=SimpleNamespace(symbol='frxEURUSD'),duration_s=900)
    orch.forex_cycle_input=dict(candidate=candidate,trusted_scope=dict(S),contexts=contexts,eligible_symbols=frozenset(['frxEURUSD']))
    fakeclient=SimpleNamespace(buy=Mock(side_effect=AssertionError('buy called')))
    orch.executor=SimpleNamespace(execute=AsyncMock(side_effect=AssertionError('execute called')),client=fakeclient)
    orch._run_baseline_cycle=AsyncMock(side_effect=AssertionError('fallback baseline called'))
    return orch,client,fakeclient

@pytest.mark.asyncio
async def test_on_real_six_wrappers_five_missing_hold_zero_buy():
    orch,client,fake=enabled()
    await orch.run_cycle()
    assert len(client.calls)==6
    rows=orch.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'").fetchall()
    assert len(rows)==1
    # Bug 32: 6 direcionais atingem o quorum de 5; HOLD/zero buy
    # segue pelo gate de execucao, nao mais por quorum.
    payload=json.loads(rows[0][0]);assert payload['result']=='HOLD' and payload['reason']=='CALL'
    assert set(payload['missing'])=={'analyst_technical','analyst_volatility','entry_timer','timemachine','analyst_context_score'}
    assert not payload['execution_allowed']
    votes=json.loads(orch.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_decision'").fetchone()[0])['votes']
    assert len(votes)==11 and sum(v['status']=='available' for v in votes)==6
    assert fake.buy.call_count==0 and orch.executor.execute.await_count==0
    assert orch._run_baseline_cycle.await_count==0

@pytest.mark.asyncio
@pytest.mark.parametrize('explicit',[False,True])
async def test_off_baseline_and_import_bomb(monkeypatch,explicit):
    kwargs={'forex_directional_enabled':False} if explicit else {}
    def provider_bomb():raise AssertionError('forex input read while OFF')
    orch=Orchestrator(forex_cycle_input=provider_bomb,**kwargs)
    baseline=AsyncMock();hunter=Mock()
    orch._run_baseline_cycle=baseline;orch._maybe_run_hunter=hunter
    orch._run_forex_directional_cycle=AsyncMock(side_effect=AssertionError('route called'))
    original=builtins.__import__
    def checked(name,*args,**kwargs):
        if name in ('engine.agents.directional_contract','engine.agents.directional_selection'):raise AssertionError('forex import while OFF')
        return original(name,*args,**kwargs)
    spy=Mock(side_effect=checked);monkeypatch.setattr(builtins,'__import__',spy)
    await orch.run_cycle()
    baseline.assert_awaited_once();hunter.assert_called_once()
    orch._run_forex_directional_cycle.assert_not_awaited()

@pytest.mark.parametrize('bad',[1,0,'true',None])
def test_flag_strict_bool(bad):
    with pytest.raises(ValueError):Orchestrator(forex_directional_enabled=bad)

@pytest.mark.asyncio
async def test_on_missing_input_hold_no_fallback():
    orch,_,fake=enabled();orch.forex_cycle_input=None
    await orch.run_cycle()
    assert fake.buy.call_count==0 and orch._run_baseline_cycle.await_count==0
    assert json.loads(orch.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'").fetchone()[0])['reason']=='input_missing'

@pytest.mark.asyncio
@pytest.mark.parametrize('bad',['symbol','duration','scope','packet'])
async def test_invalid_packet_before_llm(bad):
    orch,client,fake=enabled();p=orch.forex_cycle_input
    if bad=='symbol':p['candidate'].signal.symbol='R_100'
    elif bad=='duration':p['candidate'].duration_s=60
    elif bad=='scope':p['trusted_scope']['symbol']='frxGBPUSD'
    else:p.pop('contexts')
    with pytest.raises(ValueError):await orch.run_cycle()
    assert len(client.calls)==0 and fake.buy.call_count==0


def test_on_constructor_forex_allowlist():
    orch=Orchestrator(forex_directional_enabled=True,symbols=['frxEURUSD'],duration_s=900)
    assert orch.symbols==['frxEURUSD']
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    assert orch.allowed_symbols==FOREX_UNIVERSE_20261112  # 25 (issue 8)
    with pytest.raises(ValueError):Orchestrator(forex_directional_enabled=True,allowed_symbols=['R_100'])
