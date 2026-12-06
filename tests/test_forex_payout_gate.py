"""Tests for forex payout gate filter (PAYOUT_BELOW_MIN)."""
import json
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from test_forex_run_cycle_gate import enabled
from engine.orchestrator import Orchestrator
from engine.config import get_settings
from engine.models import Mode


@pytest.fixture(autouse=True)
def _clear_payout_env(monkeypatch):
    """Clear FOREX_MIN_PAYOUT_TOTAL and cache before/after each test."""
    monkeypatch.delenv('FOREX_MIN_PAYOUT_TOTAL', raising=False)
    get_settings.cache_clear()
    yield
    monkeypatch.delenv('FOREX_MIN_PAYOUT_TOTAL', raising=False)
    get_settings.cache_clear()


def _apply_payout_config(orch, forex_payout_total_config):
    """Apply validated payout config attributes to an existing enabled orchestrator."""
    if forex_payout_total_config is not None:
        # Create a fresh orchestrator to run constructor validation, then copy attrs
        temp = Orchestrator(
            Mode.OBSERVE,
            conn=orch.conn,
            symbols=orch.symbols,
            agents=orch.agents,
            executor=orch.executor,
            duration_s=900,
            forex_directional_enabled=True,
            forex_payout_total_config=forex_payout_total_config,
        )
        orch.forex_payout_total_config = temp.forex_payout_total_config
        orch.forex_min_payout_total = temp.forex_min_payout_total
        orch.forex_payout_filtered_signals = 0
        orch._forex_payout_filtered_keys = set()
    else:
        orch.forex_payout_total_config = None
        orch.forex_min_payout_total = None
        orch.forex_payout_filtered_signals = 0
        orch._forex_payout_filtered_keys = set()


def holds(orch):
    return [json.loads(x[0]) for x in orch.conn.execute(
        "SELECT payload FROM journal WHERE kind='forex_directional_hold'")]

NOW = datetime.fromtimestamp(1700000000, timezone.utc)


@pytest.mark.asyncio
async def test_payout_below_min_cuts_no_llm_calls():
    """1.74 < 1.75 -> HOLD PAYOUT_BELOW_MIN, zero LLM calls, source config."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.74'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)

    await orch.run_cycle()

    assert len(client.calls) == 0
    assert fake.buy.call_count == 0
    assert orch.executor.execute.await_count == 0

    h = holds(orch)[-1]
    assert h['result'] == 'HOLD'
    assert h['reason'] == 'PAYOUT_BELOW_MIN'
    assert h['payout_total'] == '1.74'
    assert h['min_payout_total'] == '1.75'
    assert h['payout_source'] == 'config'
    assert h['payout_is_live'] is False
    assert h['filtered_signals_count'] == 1
    assert h['execution_allowed'] is False
    assert h['phase'] == 'prep'


@pytest.mark.asyncio
async def test_payout_at_boundary_1_75_proceeds_to_analysis():
    """1.75 == 1.75 -> proceeds to analysis (6 LLM calls), not filtered."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.75'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)

    await orch.run_cycle()

    assert len(client.calls) == 6
    h = holds(orch)[-1]
    assert h['reason'] != 'PAYOUT_BELOW_MIN'


@pytest.mark.asyncio
async def test_payout_above_min_1_80_proceeds():
    """1.80 > 1.75 -> proceeds to analysis."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.80'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)

    await orch.run_cycle()

    assert len(client.calls) == 6
    h = holds(orch)[-1]
    assert h['reason'] != 'PAYOUT_BELOW_MIN'


@pytest.mark.asyncio
async def test_env_threshold_1_80_cuts_1_79(monkeypatch):
    """Env threshold 1.80, payout 1.79 -> filtered."""
    monkeypatch.setenv('FOREX_MIN_PAYOUT_TOTAL', '1.80')
    get_settings.cache_clear()

    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.79'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)

    await orch.run_cycle()

    assert len(client.calls) == 0
    h = holds(orch)[-1]
    assert h['reason'] == 'PAYOUT_BELOW_MIN'
    assert h['min_payout_total'] == '1.80'


@pytest.mark.asyncio
async def test_invalid_forex_payout_total_config_rejected():
    """Invalid values rejected at constructor."""
    with pytest.raises(ValueError, match='boolean'):
        Orchestrator(forex_directional_enabled=True, forex_payout_total_config=True)

    with pytest.raises(ValueError, match='boolean'):
        Orchestrator(forex_directional_enabled=True, forex_payout_total_config=False)

    with pytest.raises(ValueError, match='valid decimal'):
        Orchestrator(forex_directional_enabled=True, forex_payout_total_config='not-a-number')

    with pytest.raises(ValueError, match='finite'):
        Orchestrator(forex_directional_enabled=True, forex_payout_total_config=Decimal('NaN'))

    with pytest.raises(ValueError, match='between 1 and 100'):
        Orchestrator(forex_directional_enabled=True, forex_payout_total_config=Decimal('0.5'))

    with pytest.raises(ValueError, match='between 1 and 100'):
        Orchestrator(forex_directional_enabled=True, forex_payout_total_config=Decimal('101'))


@pytest.mark.asyncio
async def test_default_none_legacy_unchanged():
    """forex_payout_total_config=None (default) -> legacy path unchanged, 6 LLM calls."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, None)
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)

    await orch.run_cycle()

    assert len(client.calls) == 6
    h = holds(orch)[-1]
    assert h['reason'] != 'PAYOUT_BELOW_MIN'


@pytest.mark.asyncio
async def test_duplicate_same_signal_not_double_counted():
    """Same signal_id+symbol+entry_ms repeated -> filtered_signals_count stays 1."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.74'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)

    await orch.run_cycle()
    assert holds(orch)[-1]['filtered_signals_count'] == 1

    await orch.run_cycle()
    assert holds(orch)[-1]['filtered_signals_count'] == 1

    await orch.run_cycle()
    assert holds(orch)[-1]['filtered_signals_count'] == 1


@pytest.mark.asyncio
async def test_new_signal_id_increments_count():
    """New signal_id increments filtered_signals_count."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.74'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)

    await orch.run_cycle()
    assert holds(orch)[-1]['filtered_signals_count'] == 1

    orch.forex_cycle_input['trusted_scope']['signal_id'] = 'sig-new-123'
    await orch.run_cycle()
    assert holds(orch)[-1]['filtered_signals_count'] == 2


@pytest.mark.asyncio
async def test_other_symbol_still_rejected():
    """Invalid symbol still rejected before payout filter (scope validation first)."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.74'))
    orch.forex_cycle_input['candidate'].signal.symbol = 'R_100'
    orch.forex_cycle_input['trusted_scope']['symbol'] = 'R_100'
    orch.forex_cycle_input['eligible_symbols'] = frozenset(['R_100'])

    with pytest.raises(ValueError, match='invalid_forex_cycle_scope'):
        await orch.run_cycle()

    assert len(client.calls) == 0


@pytest.mark.asyncio
async def test_stale_timing_still_priority():
    """Stale candle timing still takes priority over payout filter."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.74'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(
        next_entry_ms=1700000900000,
        candle_asof_ms=1700000000000 - 60001  # stale
    )

    await orch.run_cycle()

    h = holds(orch)[-1]
    assert h['reason'] == 'candle_stale'
    assert len(client.calls) == 0


# Interface fixtures only. Selection is supplied explicitly to isolate payout gating;
# this is not a claim of operational quorum or a forced production entry.
from types import SimpleNamespace
from engine.data.forex_proposal import DerivForexProposal, REQUIRED_ENDPOINT


def live_fixture(monkeypatch, side='CALL', selected='1.72', opposite='1.82', symbol='frxEURUSD', threshold='1.75'):
    monkeypatch.setenv('FOREX_MIN_PAYOUT_TOTAL', threshold)
    get_settings.cache_clear()
    orch, client, fake = enabled()
    clock = {'mono':100., 'wall':NOW}
    session = dict(account_id='DOTFAKE01',account_type='demo',currency='USD',status='active',endpoint=REQUIRED_ENDPOINT,generation=1)
    requests=[]; order=[]; hooks={}
    async def transport(req):
        order.append('proposal')
        assert order[0:2] == ['votes','selection']
        assert req['underlying_symbol']==symbol and req['amount']==1 and req['duration']==15
        assert set(req)=={'proposal','amount','basis','contract_type','currency','duration','duration_unit','underlying_symbol','req_id'}
        assert 'subscribe' not in req
        requests.append(dict(req))
        if 'transport' in hooks:
            result=hooks['transport'](req,len(requests))
            if result is not None:return result
        return dict(msg_type='proposal',req_id=req['req_id'],echo_req=dict(req),proposal=dict(id='fixture-proposal',ask_price='1.0',payout=selected if req['contract_type']==side else opposite))
    adapter=DerivForexProposal(transport,lambda:dict(session),clock=lambda:clock['mono'],stake_usd=Decimal('1'),account_id='DOTFAKE01')
    orch.forex_proposal_adapter=adapter
    orch.forex_min_payout_total=get_settings().forex_min_payout_total
    orch.forex_payout_total_config=Decimal('100') # MUST NOT substitute for proposal.
    orch.clock=lambda:clock['wall'];orch.forex_monotonic=lambda:clock['mono']
    orch.symbols=[symbol];orch.allowed_symbols=frozenset([symbol])
    orch.forex_cycle_input['candidate'].signal.symbol=symbol
    orch.forex_cycle_input['trusted_scope']=dict(orch.forex_cycle_input['trusted_scope'],symbol=symbol)
    orch.forex_cycle_input['eligible_symbols']=frozenset([symbol])
    async def collect(*args,**kwargs):
        order.append('votes')
        return {'envelope':SimpleNamespace(agents=[])}
    def select(*args,**kwargs):
        order.append('selection')
        return SimpleNamespace(result=hooks.get('selection',side))
    orch.collect_forex_votes=collect;orch.select_forex_votes=select
    return orch,requests,clock,session,hooks,fake


@pytest.mark.asyncio
@pytest.mark.parametrize('side,chosen,other,expected,symbol',[
    ('CALL','1.72','1.82','PAYOUT_BELOW_MIN','frxEURUSD'),
    ('PUT','1.82','1.72','PUT','frxEURUSD'),
    ('CALL','1.82','1.73','CALL','frxUSDJPY'),
    ('CALL','1.75','1.80','CALL','frxEURUSD'),
])
async def test_live_direction_after_vote_and_exact_minimum(monkeypatch,side,chosen,other,expected,symbol):
    orch,reqs,clock,session,hooks,fake=live_fixture(monkeypatch,side,chosen,other,symbol)
    await orch.run_cycle()
    h=holds(orch)[-1]
    assert [r['contract_type'] for r in reqs]==[side,'PUT' if side=='CALL' else 'CALL']
    assert h['reason']==expected and h['selector_result']==side
    assert h['raw_payout']==chosen and h['ask_price']=='1.0' and Decimal(h['payout_total'])==Decimal(chosen)
    assert h['min_payout_total']=='1.75' and h['opposite_payout']==other
    assert h['payout_is_live'] is True and not h['execution_allowed']
    assert 'fixture-proposal' not in json.dumps(h)
    if expected=='PAYOUT_BELOW_MIN':assert h['skip_reason']=='payout_below_min' and h['filtered_signals_count']==1
    assert fake.buy.call_count==0 and orch.executor.execute.await_count==0


@pytest.mark.asyncio
async def test_live_env_threshold_and_dedup(monkeypatch):
    orch,reqs,clock,session,hooks,fake=live_fixture(monkeypatch,selected='1.79',threshold='1.80')
    await orch.run_cycle();await orch.run_cycle()
    assert holds(orch)[-1]['reason']=='PAYOUT_BELOW_MIN'
    assert holds(orch)[-1]['min_payout_total']=='1.80'
    assert orch.forex_payout_filtered_signals==1 and len(reqs)==4


@pytest.mark.asyncio
@pytest.mark.parametrize('result',['NO_TRADE_QUORUM','NO_TRADE_TIE','NO_TRADE_MARGIN'])
async def test_live_no_selection_no_proposals(monkeypatch,result):
    orch,reqs,clock,session,hooks,fake=live_fixture(monkeypatch)
    hooks['selection']=result
    await orch.run_cycle()
    assert reqs==[] and holds(orch)[-1]['reason']==result


@pytest.mark.asyncio
@pytest.mark.parametrize('failure',['error','missing','generation','account'])
async def test_live_chosen_unavailable_never_zero_or_config_fallback(monkeypatch,failure):
    orch,reqs,clock,session,hooks,fake=live_fixture(monkeypatch,selected='1.82')
    def change(req,count):
        if failure=='generation':session['generation']=2
        if failure=='account':session['account_id']='REAL'
        if failure=='error':return {'error':{'code':'fixture'},'req_id':req['req_id']}
        if failure=='missing':return dict(msg_type='proposal',req_id=req['req_id'],proposal=dict(id='fixture',ask_price=1))
    hooks['transport']=change
    await orch.run_cycle()
    h=holds(orch)[-1]
    assert h['reason']=='PAYOUT_UNAVAILABLE' and h['result']=='SKIP'
    assert h['payout_total'] is None and h['raw_payout'] is None and not h['payout_is_live']
    assert len(reqs)==1 and orch.forex_payout_filtered_signals==0


@pytest.mark.asyncio
async def test_live_opposite_failure_does_not_replace_chosen(monkeypatch):
    orch,reqs,clock,session,hooks,fake=live_fixture(monkeypatch,selected='1.82')
    def change(req,count):
        if count==2:return {'error':{}}
    hooks['transport']=change
    await orch.run_cycle()
    h=holds(orch)[-1]
    assert h['reason']=='CALL' and h['opposite_payout'] is None and h['opposite_status']=='unavailable'
    assert h['payout_is_live'] and h['raw_payout']=='1.82'


@pytest.mark.asyncio
async def test_live_opposite_wait_expires_chosen(monkeypatch):
    orch,reqs,clock,session,hooks,fake=live_fixture(monkeypatch,selected='1.82')
    def change(req,count):
        if count==2:clock['mono']=106.
    hooks['transport']=change
    await orch.run_cycle()
    assert len(reqs)==2 and holds(orch)[-1]['reason']=='PAYOUT_UNAVAILABLE'


@pytest.mark.asyncio
@pytest.mark.parametrize('failure',['candle','entry','latency'])
async def test_live_time_eligibility_rechecked_after_actual_proposal_await(monkeypatch,failure):
    from datetime import timedelta
    orch,reqs,clock,session,hooks,fake=live_fixture(monkeypatch,selected='1.82')
    # Final phase, current candle age zero, entry 30 seconds away.
    orch.forex_cycle_input['timing']=dict(next_entry_ms=1700000030000,candle_asof_ms=1700000000000)
    def change(req,count):
        if count==1:
            if failure=='candle':clock['wall']=NOW+timedelta(seconds=61)
            if failure=='entry':clock['wall']=NOW+timedelta(seconds=31)
            if failure=='latency':clock['mono']=161.
    hooks['transport']=change
    await orch.run_cycle()
    h=holds(orch)[-1]
    assert len(reqs)==2
    assert h['reason']==('final_latency_exceeded' if failure=='latency' else 'entry_elapsed')
    assert not h['execution_allowed'] and orch.forex_payout_filtered_signals==0


def test_live_constructor_rejects_unverified_quote_provider_and_loads_minimum():
    with pytest.raises(ValueError,match='DerivForexProposal'):
        Orchestrator(forex_directional_enabled=True,forex_proposal_adapter=object())
    adapter=DerivForexProposal(None,lambda:None,stake_usd=Decimal('1'),account_id='DOTFAKE01')
    orch=Orchestrator(forex_directional_enabled=True,forex_proposal_adapter=adapter,forex_stake_usd=Decimal('1'))
    assert orch.forex_min_payout_total==Decimal('1.75')


@pytest.mark.asyncio
async def test_audit_input_missing(monkeypatch):
    """input_missing -> higher_payout_side None, higher_payout_status unavailable, comparison_basis payout_total_ratio."""
    orch, client, fake = enabled()
    orch.forex_cycle_input = None
    await orch.run_cycle()
    h = holds(orch)[-1]
    assert h['reason'] == 'input_missing'
    assert h['higher_payout_side'] is None
    assert h['higher_payout_status'] == 'unavailable'
    assert h['comparison_basis'] == 'payout_total_ratio'


@pytest.mark.asyncio
async def test_audit_entry_elapsed(monkeypatch):
    """entry_elapsed -> higher_payout_side None, higher_payout_status unavailable, comparison_basis payout_total_ratio."""
    orch, client, fake = enabled()
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000000000, candle_asof_ms=1700000000000)
    await orch.run_cycle()
    h = holds(orch)[-1]
    assert h['reason'] == 'entry_elapsed'
    assert h['higher_payout_side'] is None
    assert h['higher_payout_status'] == 'unavailable'
    assert h['comparison_basis'] == 'payout_total_ratio'


@pytest.mark.asyncio
async def test_audit_config_below_min(monkeypatch):
    """config threshold below min -> PAYOUT_BELOW_MIN, higher_payout_side None, higher_payout_status unavailable, comparison_basis payout_total_ratio."""
    orch, client, fake = enabled()
    _apply_payout_config(orch, Decimal('1.74'))
    orch.clock = lambda: NOW
    orch.forex_monotonic = lambda: 100.
    orch.forex_cycle_input['timing'] = dict(next_entry_ms=1700000900000, candle_asof_ms=1700000000000)
    await orch.run_cycle()
    h = holds(orch)[-1]
    assert h['reason'] == 'PAYOUT_BELOW_MIN'
    assert h['higher_payout_side'] is None
    assert h['higher_payout_status'] == 'unavailable'
    assert h['comparison_basis'] == 'payout_total_ratio'


@pytest.mark.asyncio
@pytest.mark.parametrize('side,chosen,other,expected,symbol', [
    ('CALL', '1.80', '1.80', 'CALL', 'frxEURUSD'),  # TIE -> chosen side wins
    ('CALL', '1.72', '1.82', 'PAYOUT_BELOW_MIN', 'frxEURUSD'),
    ('PUT', '1.82', '1.72', 'PUT', 'frxEURUSD'),
    ('CALL', '1.82', '1.73', 'CALL', 'frxUSDJPY'),
])
async def test_live_parametrized_winner(monkeypatch, side, chosen, other, expected, symbol):
    """Extended parametrized winner with TIE case; 2 requests, no execution, preserve chosen."""
    orch, reqs, clock, session, hooks, fake = live_fixture(monkeypatch, side, chosen, other, symbol)
    await orch.run_cycle()
    h = holds(orch)[-1]
    assert [r['contract_type'] for r in reqs] == [side, 'PUT' if side == 'CALL' else 'CALL']
    assert h['reason'] == expected
    assert h['selector_result'] == side
    assert h['raw_payout'] == chosen
    assert Decimal(h['payout_total']) == Decimal(chosen)
    assert h['min_payout_total'] == '1.75'
    assert h['opposite_payout'] == other
    assert h['payout_is_live'] is True
    assert not h['execution_allowed']
    assert fake.buy.call_count == 0
    assert orch.executor.execute.await_count == 0
    # Higher payout audit
    chosen_dec = Decimal(chosen)
    other_dec = Decimal(other)
    if chosen_dec == other_dec:
        assert h['higher_payout_side'] == 'TIE'
    elif chosen_dec > other_dec:
        assert h['higher_payout_side'] == side
    else:
        assert h['higher_payout_side'] == 'PUT' if side == 'CALL' else 'CALL'
    assert h['higher_payout_status'] == 'valid'


@pytest.mark.asyncio
async def test_live_second_put_freshness_fail_detailed(monkeypatch):
    """Second PUT freshness fails (closure count 2) -> delegate original except second PUT raises; CALL still CALL, payout live, higher None unavailable, 2 proposals, zero Fake buy/executor."""
    orch, reqs, clock, session, hooks, fake = live_fixture(monkeypatch, side='CALL', selected='1.82', opposite='1.85')
    original = orch.forex_proposal_adapter.freshness
    put_calls = 0
    def freshness(q, s, side):
        nonlocal put_calls
        if side == 'PUT':
            put_calls += 1
            if put_calls == 2:
                raise RuntimeError('stale_put_freshness')
        return original(q, s, side)
    orch.forex_proposal_adapter.freshness = freshness
    await orch.run_cycle()
    h = holds(orch)[-1]
    assert h['reason'] == 'CALL'
    assert h['payout_is_live'] is True
    assert h['higher_payout_side'] is None
    assert h['higher_payout_status'] == 'unavailable'
    assert len(reqs) == 2
    assert put_calls == 2
    assert fake.buy.call_count == 0
    assert orch.executor.execute.await_count == 0
