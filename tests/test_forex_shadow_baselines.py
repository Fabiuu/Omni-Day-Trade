"""Tests for forex_shadow_baselines: deterministic plans, settled outcomes, validation."""
from decimal import Decimal
import json
import pytest
from engine.agents.forex_shadow_baselines import (
    plan_baselines,
    settle_baselines,
    VALID_PAIRS,
    SCOPE_DURATION,
    DEFAULT_SEED,
    MAX_EPOCH,
    MAX_SEED,
)

import engine.agents.forex_shadow_baselines as mod
_det_call = mod._det_call
_bit = mod._bit
_plan = mod._plan

PAIRS = VALID_PAIRS
SIGNAL = 'sig-123'
EPOCH = 1700000000

def prices_fixture(symbol, entry_epoch, exit_price, provenance='verified_demo_prices'):
    return {
        'symbol': symbol,
        'entry_epoch': entry_epoch,
        'expiry_epoch': entry_epoch + SCOPE_DURATION,
        'entry_price': Decimal('1.10000'),
        'exit_price': Decimal(str(exit_price)),
        'provenance': provenance,
    }

def payouts_fixture(symbol, entry_epoch, call_val, put_val, provenance='fixture-quote-1'):
    return {
        'symbol': symbol,
        'entry_epoch': entry_epoch,
        'expiry_epoch': entry_epoch + SCOPE_DURATION,
        'provenance': provenance,
        'CALL': Decimal(str(call_val)),
        'PUT': Decimal(str(put_val)),
    }

def test_sha256_bit_deterministic():
    data = b'test'
    assert _bit(data) in (0, 1)
    assert _bit(data) == _bit(data)

def test_deterministic_call_stable_across_restarts():
    for _ in range(10):
        assert _det_call(SIGNAL, PAIRS[0], EPOCH, DEFAULT_SEED) == _det_call(SIGNAL, PAIRS[0], EPOCH, DEFAULT_SEED)

def test_deterministic_call_seed19_both_sides_over_100_signals():
    calls = puts = 0
    for i in range(100):
        sid = f'sig-{i:03d}'
        if _det_call(sid, PAIRS[0], EPOCH, DEFAULT_SEED):
            calls += 1
        else:
            puts += 1
    assert calls > 0 and puts > 0, f'seed19 only produced CALL={calls} PUT={puts} over 100 signals'

def test_seeded_coin_distribution_1000_seeds():
    """Across 1000 seeds, CALL proportion must be 45-55%."""
    calls = 0
    for seed in range(1000):
        _, p2 = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=seed)
        if p2['side'] == 'CALL':
            calls += 1
    prop = calls / 1000.0
    assert 0.45 <= prop <= 0.55, f'seeded_coin CALL proportion {prop:.3f} outside 45-55%'

def test_plan_baselines_kind_and_sides():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=42)
    assert len(plans) == 2
    p1, p2 = plans
    assert p1['kind'] == 'always_call'
    assert p1['side'] == 'CALL'
    assert p2['kind'] == 'seeded_coin'
    assert p2['side'] in ('CALL', 'PUT')
    for p in plans:
        assert p['stage'] == 'planned'
        assert p['hypothetical'] is True
        assert p['execution_allowed'] is False
        assert p['profit'] is None
        assert p['result'] is None
        assert p['payout'] is None
        assert p['symbol'] == PAIRS[0]
        assert p['entry_epoch'] == EPOCH
        assert p['expiry_epoch'] == EPOCH + SCOPE_DURATION
        assert p['seed'] == 42
        # New fixed scope fields
        assert p['currency'] == 'USD'
        assert p['stake'] == '1'
        assert p['duration_s'] == 900
        assert p['environment'] == 'demo'

def test_plan_baselines_all_three_pairs():
    for pair in PAIRS:
        plans = plan_baselines(SIGNAL, pair, EPOCH)
        assert len(plans) == 2
        for p in plans:
            assert p['symbol'] == pair

def test_plan_baselines_seed_default_19():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    assert plans[0]['seed'] == DEFAULT_SEED
    assert plans[1]['seed'] == DEFAULT_SEED

def test_plan_baselines_expiry_exact_900():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    for p in plans:
        assert p['expiry_epoch'] == p['entry_epoch'] + SCOPE_DURATION

def test_plan_baselines_input_validation():
    with pytest.raises(ValueError, match='invalid pair'):
        plan_baselines(SIGNAL, 'frxINVALID', EPOCH)
    with pytest.raises(ValueError, match='signal_id'):
        plan_baselines('', PAIRS[0], EPOCH)
    with pytest.raises(ValueError, match='signal_id'):
        plan_baselines(123, PAIRS[0], EPOCH)
    with pytest.raises(ValueError, match='signal_id'):
        plan_baselines('a'*97, PAIRS[0], EPOCH)
    with pytest.raises(ValueError, match='signal_id'):
        plan_baselines('bad@char', PAIRS[0], EPOCH)
    with pytest.raises(ValueError, match='entry_epoch'):
        plan_baselines(SIGNAL, PAIRS[0], 0)
    with pytest.raises(ValueError, match='entry_epoch'):
        plan_baselines(SIGNAL, PAIRS[0], -1)
    with pytest.raises(ValueError, match='entry_epoch'):
        plan_baselines(SIGNAL, PAIRS[0], True)
    with pytest.raises(ValueError, match='entry_epoch'):
        plan_baselines(SIGNAL, PAIRS[0], 1.5)
    with pytest.raises(ValueError, match='entry_epoch'):
        plan_baselines(SIGNAL, PAIRS[0], MAX_EPOCH + 1)
    with pytest.raises(ValueError, match='seed must be int'):
        plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=True)
    with pytest.raises(ValueError, match='seed must be int'):
        plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=1.5)
    with pytest.raises(ValueError, match='seed must be int'):
        plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=-1)
    with pytest.raises(ValueError, match='seed must be int'):
        plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=MAX_SEED + 1)

def test_plan_baselines_restart_stable():
    for _ in range(5):
        p1 = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=42)
        p2 = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=42)
        assert p1[0] == p2[0]
        assert p1[1] == p2[1]

def test_settle_baselines_call_win_put_loss():
    put_seed = None
    for s in range(100):
        _, p2 = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=s)
        if p2['side'] == 'PUT':
            put_seed = s
            break
    assert put_seed is not None, 'no PUT found in seed range'

    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=put_seed)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    p1, p2 = settled
    assert p1['side'] == 'CALL'
    assert p1['result'] == 'win'
    assert Decimal(p1['profit']) == Decimal('0.85')
    assert Decimal(p1['payout_total']) == Decimal('1.85')
    assert p2['side'] == 'PUT'
    assert p2['result'] == 'loss'
    assert Decimal(p2['profit']) == Decimal('-1')
    assert Decimal(p2['payout_total']) == Decimal('1.75')

def test_settle_baselines_put_win():
    put_seed = None
    for s in range(100):
        _, p2 = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=s)
        if p2['side'] == 'PUT':
            put_seed = s
            break
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=put_seed)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.09990')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    p1, p2 = settled
    assert p1['side'] == 'CALL'
    assert p1['result'] == 'loss'
    assert Decimal(p1['profit']) == Decimal('-1')
    assert Decimal(p1['payout_total']) == Decimal('1.85')
    assert p2['side'] == 'PUT'
    assert p2['result'] == 'win'
    assert Decimal(p2['profit']) == Decimal('0.75')
    assert Decimal(p2['payout_total']) == Decimal('1.75')

def test_settle_baselines_tie_unavailable_retains_payout():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10000')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    for s in settled:
        assert s['result'] == 'unavailable'
        assert s['reason'] == 'tie_policy_unverified'
        assert s['profit'] is None
        assert s['payout_total'] is not None
        assert Decimal(s['payout_total']) == payouts[s['side']]

def test_settle_baselines_missing_payout_side_unavailable():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = dict(payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75'))
    del payouts['CALL']
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    for s in settled:
        assert s['result'] == 'unavailable'
        assert s['reason'] == 'payout_CALL_missing'
        assert s['profit'] is None
        assert s['payout_total'] is None

def test_settle_baselines_missing_call_side_put_has_payout():
    put_seed = None
    for s in range(100):
        _, p2 = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=s)
        if p2['side'] == 'PUT':
            put_seed = s
            break
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=put_seed)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = dict(payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75'))
    del payouts['CALL']
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    p1, p2 = settled
    assert p1['reason'] == 'payout_CALL_missing'
    assert p2['result'] == 'loss'
    assert Decimal(p2['payout_total']) == Decimal('1.75')

def test_settle_baselines_invalid_payout_value_raises():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = dict(payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75'))
    payouts['CALL'] = Decimal('0.5')
    with pytest.raises(ValueError, match='payout CALL must be finite Decimal >= 1'):
        settle_baselines(plans, prices=prices, payouts=payouts)
    payouts['CALL'] = Decimal('nan')
    with pytest.raises(ValueError, match='payout CALL must be finite Decimal >= 1'):
        settle_baselines(plans, prices=prices, payouts=payouts)
    payouts['CALL'] = 1.85
    with pytest.raises(ValueError, match='payout CALL must be finite Decimal >= 1'):
        settle_baselines(plans, prices=prices, payouts=payouts)

def test_settle_baselines_prices_validation():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    base = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')

    settled = settle_baselines(plans, prices=None, payouts=payouts)
    for s in settled:
        assert s['result'] == 'unavailable'
        assert s['reason'] == 'prices_unavailable'
        assert s['entry_price'] is None
        assert s['exit_price'] is None

    for k in base:
        bad = {k2: v for k2, v in base.items() if k2 != k}
        settled = settle_baselines(plans, prices=bad, payouts=payouts)
        for s in settled:
            assert s['result'] == 'unavailable'
            assert s['reason'] == 'prices_unavailable'

    bad = dict(base, symbol=PAIRS[1])
    with pytest.raises(ValueError, match='symbol mismatch'):
        settle_baselines(plans, prices=bad, payouts=payouts)
    bad = dict(base, entry_epoch=EPOCH + 1)
    with pytest.raises(ValueError, match='entry_epoch mismatch'):
        settle_baselines(plans, prices=bad, payouts=payouts)
    bad = dict(base, expiry_epoch=EPOCH + SCOPE_DURATION + 1)
    with pytest.raises(ValueError, match='expiry_epoch mismatch'):
        settle_baselines(plans, prices=bad, payouts=payouts)
    bad = dict(base, provenance='')
    with pytest.raises(ValueError, match='provenance must be nonempty'):
        settle_baselines(plans, prices=bad, payouts=payouts)
    for field in ('entry_price', 'exit_price'):
        bad = dict(base, **{field: 1.1})
        with pytest.raises(ValueError, match=f'{field} must be finite positive Decimal'):
            settle_baselines(plans, prices=bad, payouts=payouts)
        bad = dict(base, **{field: Decimal('-1')})
        with pytest.raises(ValueError, match=f'{field} must be finite positive Decimal'):
            settle_baselines(plans, prices=bad, payouts=payouts)
        bad = dict(base, **{field: Decimal('nan')})
        with pytest.raises(ValueError, match=f'{field} must be finite positive Decimal'):
            settle_baselines(plans, prices=bad, payouts=payouts)
        bad = dict(base, **{field: Decimal('inf')})
        with pytest.raises(ValueError, match=f'{field} must be finite positive Decimal'):
            settle_baselines(plans, prices=bad, payouts=payouts)

def test_settle_baselines_payouts_validation():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    base = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')

    settled = settle_baselines(plans, prices=prices, payouts=None)
    for s in settled:
        assert s['result'] == 'unavailable'
        assert s['reason'] == 'payout_evidence_missing'

    for k in ('symbol','entry_epoch','expiry_epoch','provenance'):
        bad = {k2: v for k2, v in base.items() if k2 != k}
        settled = settle_baselines(plans, prices=prices, payouts=bad)
        for s in settled:
            assert s['result'] == 'unavailable'
            assert s['reason'] == 'payout_evidence_missing'

    bad = dict(base, symbol=PAIRS[1])
    with pytest.raises(ValueError, match='payouts symbol mismatch'):
        settle_baselines(plans, prices=prices, payouts=bad)
    bad = dict(base, entry_epoch=EPOCH + 1)
    with pytest.raises(ValueError, match='payouts entry_epoch mismatch'):
        settle_baselines(plans, prices=prices, payouts=bad)
    bad = dict(base, expiry_epoch=EPOCH + SCOPE_DURATION + 1)
    with pytest.raises(ValueError, match='payouts expiry_epoch mismatch'):
        settle_baselines(plans, prices=prices, payouts=bad)
    bad = dict(base, provenance='')
    with pytest.raises(ValueError, match='payouts provenance must be nonempty'):
        settle_baselines(plans, prices=prices, payouts=bad)

def test_settle_baselines_plans_mismatch_and_forged():
    plans1 = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    plans2 = plan_baselines('other', PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')

    with pytest.raises(ValueError, match='plans mismatch'):
        settle_baselines((plans1[0], plans2[0]), prices=prices, payouts=payouts)

    # Forged: wrong side
    forged = (plans1[0], dict(plans1[1], side='PUT'))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)

    # Forged: wrong kind
    forged = (plans1[0], dict(plans1[1], kind='always_call'))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)

    # Forged: wrong expiry
    forged = (plans1[0], dict(plans1[1], expiry_epoch=EPOCH + SCOPE_DURATION + 60))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)

    # Forged: wrong hypothetical/execution_allowed
    forged = (plans1[0], dict(plans1[1], hypothetical=False))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)
    forged = (plans1[0], dict(plans1[1], execution_allowed=True))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)

    # Forged: wrong fixed scope fields
    forged = (plans1[0], dict(plans1[1], currency='EUR'))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)
    forged = (plans1[0], dict(plans1[1], stake='10'))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)
    forged = (plans1[0], dict(plans1[1], duration_s=1800))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)
    forged = (plans1[0], dict(plans1[1], environment='real'))
    with pytest.raises(ValueError, match='plans forged'):
        settle_baselines(forged, prices=prices, payouts=payouts)

def test_settle_baselines_all_three_pairs():
    for pair in PAIRS:
        plans = plan_baselines(SIGNAL, pair, EPOCH)
        prices = prices_fixture(pair, EPOCH, '1.10010')
        payouts = payouts_fixture(pair, EPOCH, '1.85', '1.75')
        settled = settle_baselines(plans, prices=prices, payouts=payouts)
        assert len(settled) == 2
        for s in settled:
            assert s['symbol'] == pair

def test_settle_baselines_scope_expiry_mismatch_fails():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = dict(prices_fixture(PAIRS[0], EPOCH, '1.10010'))
    prices['expiry_epoch'] = EPOCH + SCOPE_DURATION + 60
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    with pytest.raises(ValueError, match='expiry_epoch mismatch'):
        settle_baselines(plans, prices=prices, payouts=payouts)

def test_input_immutability():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')

    prices_before = dict(prices)
    payouts_before = dict(payouts)
    plans_before = [dict(p) for p in plans]

    settle_baselines(plans, prices=prices, payouts=payouts)

    assert prices == prices_before
    assert payouts == payouts_before
    assert [dict(p) for p in plans] == plans_before

def test_no_order_no_db_no_network_in_ast():
    import ast, inspect
    import engine.agents.forex_shadow_baselines as mod
    tree = ast.parse(inspect.getsource(mod))

    forbidden_calls = {'buy', 'authorize', 'proposal', 'execute', 'send', 'send_request', 'request', 'connect_websocket', 'connect'}
    forbidden_imports = {'websockets', 'sqlite3', 'asyncpg', 'aiosqlite', 'sqlalchemy', 'psycopg2', 'redis', 'aiohttp', 'httpx', 'requests'}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                assert n.name not in forbidden_imports, f'forbidden import: {n.name}'
        if isinstance(node, ast.ImportFrom):
            assert node.module not in forbidden_imports, f'forbidden import from: {node.module}'
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ''
            assert name not in forbidden_calls, f'forbidden call: {name}'

def test_decimal_str_outputs():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    for s in settled:
        assert isinstance(s['entry_price'], str)
        assert isinstance(s['exit_price'], str)
        assert isinstance(s['profit'], (str, type(None)))
        assert isinstance(s['payout_total'], (str, type(None)))
        if s['profit'] is not None:
            assert Decimal(s['profit']) == Decimal(s['payout_total']) - Decimal('1')
        if s['payout_total'] is not None:
            assert Decimal(s['payout_total']) == payouts[s['side']]

def test_rejects_bool_nan_inf_strings():
    with pytest.raises(ValueError):
        plan_baselines(SIGNAL, PAIRS[0], True)
    with pytest.raises(ValueError):
        plan_baselines(SIGNAL, PAIRS[0], float('nan'))
    with pytest.raises(ValueError):
        plan_baselines(SIGNAL, PAIRS[0], float('inf'))
    with pytest.raises(ValueError):
        plan_baselines(SIGNAL, PAIRS[0], '1700000000')
    with pytest.raises(ValueError):
        plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=True)
    with pytest.raises(ValueError):
        plan_baselines(SIGNAL, PAIRS[0], EPOCH, seed=float('nan'))

def test_profit_calculation_win_loss():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.92', '1.78')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    for s in settled:
        if s['side'] == 'CALL':
            assert Decimal(s['profit']) == Decimal('0.92')
            assert Decimal(s['payout_total']) == Decimal('1.92')
        else:
            assert Decimal(s['profit']) == Decimal('-1')
            assert Decimal(s['payout_total']) == Decimal('1.78')

    prices_loss = prices_fixture(PAIRS[0], EPOCH, '1.09990')
    settled = settle_baselines(plans, prices=prices_loss, payouts=payouts)
    for s in settled:
        if s['side'] == 'CALL':
            assert Decimal(s['profit']) == Decimal('-1')
            assert Decimal(s['payout_total']) == Decimal('1.92')
        else:
            assert Decimal(s['profit']) == Decimal('0.78')
            assert Decimal(s['payout_total']) == Decimal('1.78')

def test_no_broker_verification_claim():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    for s in settled:
        assert 'verified_by_caller' not in s
        assert 'broker_verified' not in s
        assert 'price_ref' in s
        assert 'payout_ref' in s
        assert s['price_ref'] == prices['provenance']
        assert s['payout_ref'] == payouts['provenance']

def test_prices_unavailable_returns_both_unavailable_no_pnl():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    settled = settle_baselines(plans, prices=None, payouts=payouts)
    assert len(settled) == 2
    for s in settled:
        assert s['result'] == 'unavailable'
        assert s['reason'] == 'prices_unavailable'
        assert s['profit'] is None
        assert s['payout_total'] is None
        assert s['entry_price'] is None
        assert s['exit_price'] is None

def test_payouts_none_returns_unavailable():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    settled = settle_baselines(plans, prices=prices, payouts=None)
    for s in settled:
        assert s['result'] == 'unavailable'
        assert s['reason'] == 'payout_evidence_missing'

def test_distinct_price_and_payout_refs():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010', provenance='price-source-1')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75', provenance='payout-source-2')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    for s in settled:
        assert s['price_ref'] == 'price-source-1'
        assert s['payout_ref'] == 'payout-source-2'
        assert s['price_ref'] != s['payout_ref']

def test_json_serialization_no_nan():
    plans = plan_baselines(SIGNAL, PAIRS[0], EPOCH)
    prices = prices_fixture(PAIRS[0], EPOCH, '1.10010')
    payouts = payouts_fixture(PAIRS[0], EPOCH, '1.85', '1.75')
    settled = settle_baselines(plans, prices=prices, payouts=payouts)
    json.dumps(settled[0], allow_nan=False)
    json.dumps(settled[1], allow_nan=False)
    settled_none = settle_baselines(plans, prices=None, payouts=payouts)
    json.dumps(settled_none[0], allow_nan=False)
    json.dumps(settled_none[1], allow_nan=False)

def test_canonical_plan_helper():
    p1 = _plan(SIGNAL, PAIRS[0], EPOCH, 42, 'always_call')
    p2 = _plan(SIGNAL, PAIRS[0], EPOCH, 42, 'seeded_coin')
    assert p1['kind'] == 'always_call'
    assert p1['side'] == 'CALL'
    assert p2['kind'] == 'seeded_coin'
    assert p2['side'] in ('CALL', 'PUT')
    # New fields in canonical plan
    for p in (p1, p2):
        assert p['currency'] == 'USD'
        assert p['stake'] == '1'
        assert p['duration_s'] == 900
        assert p['environment'] == 'demo'
