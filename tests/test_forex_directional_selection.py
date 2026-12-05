"""Explicit forex policy shares the inert selector and its strict ingress."""
from copy import deepcopy
from decimal import Decimal, localcontext, ROUND_DOWN
import pytest
from engine.agents import directional_selection as d
from engine.agents.directional_contract import AGENT_IDS
from test_directional_selection import S, W, record, run


def forex(records=None, weights=W, **changes):
    records = {a: record('CALL') for a in AGENT_IDS} if records is None else records
    args = dict(trusted_scope=dict(S), eligible_symbols=frozenset(('frxEURUSD',)),
                received_mono={a: 100 for a in records}, now_mono=100,
                policy_weights=weights, weight_version='w1', config_version='c1',
                memory_version='m1', profile='forex_v1', trusted_stake=1)
    args.update(changes)
    return d.select(records, **args)


# v22x36f (registro): quorum A>=7 OU (A>=6 E A+B>=8) com A =
# direcionais conf>0 sem o Raiden. AGENT_IDS[-n:] corta pelo fim, entao
# n=7/8/9 ficam abaixo do piso direcional; o cruzamento passa em n=10
# (A=7) e n=11 (A=8). conf>0 porque voto conf-0 nao conta (18/11 18:55).
@pytest.mark.parametrize('n,result', [(0,'NO_TRADE_QUORUM'),(6,'NO_TRADE_QUORUM'),(7,'NO_TRADE_QUORUM'),(9,'NO_TRADE_QUORUM'),(10,'CALL'),(11,'CALL')])
def test_quorum_all_eleven_and_no_authority(n,result):
    entries = {a:record('CALL',confidence=1) for a in AGENT_IDS[-n:]} if n else {}
    view = forex(entries)
    assert view.quorum_count == n and view.result == result
    assert set(view.effective_policy) == set(entries)
    assert view.profile == 'forex_v1'
    assert view.version == 'forex_selection_v1_margin10_quorum7'
    assert Decimal(view.configured_weight_sum) == n
    assert not view.execution_allowed and not view.purchase_gate and not view.calibrated


def test_single_extra_absence_and_stale_do_not_remove_other():
    entries = {a:record('CALL') for a in AGENT_IDS}
    entries[AGENT_IDS[9]] = dict(scope=dict(S),status='unavailable',action=None,confidence=None,reason_code='timeout')
    view = forex(entries)
    assert view.quorum_count == 10 and view.removed_extras == ()
    assert AGENT_IDS[10] in view.effective_policy and AGENT_IDS[9] not in view.effective_policy
    assert Decimal(view.configured_weight_sum) == 10
    receipts = {a:100 for a in entries};receipts[AGENT_IDS[0]]=69
    view = forex(entries,received_mono=receipts)
    assert view.quorum_count == 9
    assert dict(view.fallback_reasons)[AGENT_IDS[0]] == 'stale'


@pytest.mark.parametrize('winner_weight,result', [('1.100000000001','CALL'),('1.1','CALL'),('1.099999999999','NO_TRADE_MARGIN'),('0.9','NO_TRADE_TIE')])
def test_exact_decimal_boundary(winner_weight,result):
    entries = {a:record('CALL' if i<5 else 'PUT') for i,a in enumerate(AGENT_IDS[:10])}
    weights = tuple((a,winner_weight if i<5 else '0.9') for i,a in enumerate(AGENT_IDS))
    with localcontext() as ctx:
        ctx.prec=5;ctx.rounding=ROUND_DOWN
        view=forex(entries,weights)
        assert ctx.prec == 5 and ctx.rounding == ROUND_DOWN
    assert view.result == result
    if winner_weight=='1.1':
        assert Decimal(view.margin) == Decimal(view.threshold) == 1
        assert Decimal(view.configured_weight_sum) == 10


def test_confidence_log_only_bounds_two_and_no_mutation():
    entries={a:record('CALL' if i<6 else 'PUT',confidence=0 if i<6 else 1) for i,a in enumerate(AGENT_IDS)}
    before=deepcopy(entries)
    view=forex(entries)
    assert dict(view.scores)=={'CALL':'6','PUT':'5'}
    # v22x36f (registro): A = direcionais conf>0 sem Raiden = 3
    # (so 6,7,8 tem conf 1) -> NO_TRADE_QUORUM antes da margem; o
    # cenario de margem em si segue coberto pelos demais testes.
    assert view.result=='NO_TRADE_QUORUM' and entries==before
    assert forex(weights=tuple((a,'2') for a in AGENT_IDS)).result=='CALL'
    assert run().version==d.VERSION and run().result=='BUY'
    with pytest.raises(d.SelectionError):run(weights=tuple((a,'2') for a in AGENT_IDS))


@pytest.mark.parametrize('weight', ['0.49','2.01','NaN','Infinity',True,1,'-1'])
def test_invalid_weight(weight):
    with pytest.raises(d.SelectionError):forex(weights=((AGENT_IDS[0],weight),)+W[1:])


@pytest.mark.parametrize('changes', [dict(profile='other'),dict(weight_version='wrong'),dict(config_version='wrong'),dict(memory_version='wrong')])
def test_versions_and_profile(changes):
    with pytest.raises(d.SelectionError):forex(**changes)


def test_scope_and_legacy_direction_rejected():
    entries={a:record('CALL') for a in AGENT_IDS};entries[AGENT_IDS[0]]['scope']['environment']='real'
    with pytest.raises(d.SelectionError):forex(entries)
    with pytest.raises(d.SelectionError):forex({AGENT_IDS[0]:record('BUY')})


@pytest.mark.parametrize('stake',[None,0,-1,True,False,'1','abc','2.35',float('nan'),Decimal('NaN')])
def test_selector_requires_caller_stake_binding(stake):
    with pytest.raises(d.SelectionError,match='invalid_directional_envelope'):
        forex(trusted_stake=stake)


@pytest.mark.parametrize('stake',[1,2,Decimal('2.35')])
def test_selector_accepts_positive_finite_stake(stake):
    assert forex(trusted_stake=stake).winner == 'CALL'
