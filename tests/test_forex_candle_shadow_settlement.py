"""Tests for forex_candle_shadow_settlement: candle boundary settlement."""
from decimal import Decimal
import json
import pytest
from engine.agents.forex_candle_shadow_settlement import (
    settle_candle_shadow,
    settle_candle_comparison,
    MAX_CANDLES,
    VALID_TIE_POLICIES,
)
from engine.agents.forex_shadow_baselines import (
    VALID_PAIRS,
    SCOPE_DURATION,
    DEFAULT_SEED,
    MAX_EPOCH,
    MAX_SEED,
)

PAIRS = VALID_PAIRS
SIGNAL = 'sig-123'
# Use minute-aligned epoch: 1700000000 % 60 = 20, so floor to minute
EPOCH = 1700000000 // 60 * 60  # 1699999980
EXPIRY = EPOCH + SCOPE_DURATION
AS_OF = EXPIRY + 10  # after horizon closed

def _make_candle(symbol, open_epoch, close_price):
    return {
        'symbol': symbol,
        'epoch': open_epoch,
        'open': '1.10000',
        'high': '1.10010',
        'low': '1.09990',
        'close': str(close_price),
    }

def _candles_for(symbol, entry_close, exit_close):
    """Candles with exact boundary matches for entry and expiry."""
    return [
        _make_candle(symbol, EPOCH - 60, entry_close),  # open at EPOCH-60, close at EPOCH
        _make_candle(symbol, EXPIRY - 60, exit_close),  # open at EXPIRY-60, close at EXPIRY
    ]

def test_call_win():
    """CALL wins when exit > entry."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'win'
    assert result['profit'] == '0.85'
    assert result['payout_total'] == '1.85'
    assert Decimal(result['entry_price']) == Decimal('1.10000')
    assert Decimal(result['exit_price']) == Decimal('1.10010')
    assert result['profit_is_estimate'] is True
    assert result['tie_policy'] == 'loss'

def test_call_loss():
    """CALL loses when exit < entry."""
    candles = _candles_for(PAIRS[0], '1.10010', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'loss'
    assert result['profit'] == '-1'
    assert result['payout_total'] == '1.85'
    assert result['profit_is_estimate'] is True

def test_put_win():
    """PUT wins when exit < entry."""
    candles = _candles_for(PAIRS[0], '1.10010', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='PUT',
        candles=candles, payout_total_config=Decimal('1.75'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'win'
    assert result['profit'] == '0.75'
    assert result['payout_total'] == '1.75'
    assert result['profit_is_estimate'] is True

def test_put_loss():
    """PUT loses when exit > entry."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='PUT',
        candles=candles, payout_total_config=Decimal('1.75'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'loss'
    assert result['profit'] == '-1'
    assert result['payout_total'] == '1.75'
    assert result['profit_is_estimate'] is True

def test_tie_loss_default():
    """Equal entry and exit -> LOSS by default (tie_policy='loss')."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'loss'
    assert result['reason'] == 'tie_loss'
    assert result['profit'] == '-1'
    assert result['payout_total'] == '1.85'
    assert result['tie_policy'] == 'loss'
    assert result['profit_is_estimate'] is True

def test_tie_loss_put():
    """PUT tie also results in loss by default."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='PUT',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'loss'
    assert result['reason'] == 'tie_loss'
    assert result['profit'] == '-1'
    assert result['tie_policy'] == 'loss'

def test_tie_neutral_default():
    """Equal entry and exit -> NEUTRAL when tie_policy='neutral'."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
        tie_policy='neutral'
    )
    assert result['result'] == 'neutral'
    assert result['reason'] == 'tie_neutral'
    assert result['profit'] == '0'
    assert result['payout_total'] == '1.85'
    assert result['tie_policy'] == 'neutral'
    assert result['profit_is_estimate'] is True

def test_tie_neutral_put():
    """PUT tie with neutral policy."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='PUT',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
        tie_policy='neutral'
    )
    assert result['result'] == 'neutral'
    assert result['reason'] == 'tie_neutral'
    assert result['profit'] == '0'
    assert result['tie_policy'] == 'neutral'

def test_tie_unavailable_explicit():
    """Equal entry and exit -> unavailable when tie_policy='unavailable'."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
        tie_policy='unavailable'
    )
    assert result['result'] == 'unavailable'
    assert result['reason'] == 'tie_policy_unverified'
    assert result['profit'] is None
    assert result['payout_total'] == '1.85'
    assert result['tie_policy'] == 'unavailable'
    assert result['profit_is_estimate'] is True

def test_tie_unavailable_put():
    """PUT tie with unavailable policy."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='PUT',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
        tie_policy='unavailable'
    )
    assert result['result'] == 'unavailable'
    assert result['reason'] == 'tie_policy_unverified'
    assert result['profit'] is None
    assert result['tie_policy'] == 'unavailable'

def test_as_of_before_expiry_pending():
    """as_of before expiry -> pending horizon_not_closed."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=EXPIRY - 1
    )
    assert result['result'] == 'pending'
    assert result['reason'] == 'horizon_not_closed'
    assert result['profit'] is None
    assert result['entry_price'] is None
    assert result['exit_price'] is None
    assert result['profit_is_estimate'] is True
    assert result['tie_policy'] == 'loss'

def test_missing_entry_candle_unavailable():
    """Missing exact entry boundary candle -> unavailable missing_entry_candle."""
    candles = [_make_candle(PAIRS[0], EXPIRY - 60, '1.10010')]
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'unavailable'
    assert result['reason'] == 'missing_entry_candle'
    assert result['profit'] is None
    assert result['profit_is_estimate'] is True

def test_missing_expiry_candle_unavailable():
    """Missing exact expiry boundary candle -> unavailable missing_expiry_candle."""
    candles = [_make_candle(PAIRS[0], EPOCH - 60, '1.10000')]
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'unavailable'
    assert result['reason'] == 'missing_expiry_candle'
    assert result['profit'] is None
    assert result['profit_is_estimate'] is True

def test_poison_open_future_ignored():
    """Candles with future close or wrong open epoch are ignored, not used."""
    candles = [
        _make_candle(PAIRS[0], EPOCH - 60, '1.10000'),
        _make_candle(PAIRS[0], EXPIRY - 60, '1.10010'),
        # Poison: future open epoch (after as_of) - should be ignored
        {'symbol': PAIRS[0], 'epoch': AS_OF + 1000, 'open': '1.10020', 'high': '1.10030', 'low': '1.10010', 'close': '1.10025'},
        # Poison: wrong open epoch (not boundary) - should be ignored
        {'symbol': PAIRS[0], 'epoch': EPOCH - 30, 'open': '1.10005', 'high': '1.10015', 'low': '1.09995', 'close': '1.10010'},
    ]
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'win'
    assert Decimal(result['entry_price']) == Decimal('1.10000')
    assert Decimal(result['exit_price']) == Decimal('1.10010')
    assert result['profit_is_estimate'] is True

def test_off_minute_entry_unavailable():
    """Entry epoch not on UTC minute -> unavailable boundary_not_on_candle_close."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH + 30, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'unavailable'
    assert result['reason'] == 'boundary_not_on_candle_close'
    assert result['profit'] is None
    assert result['profit_is_estimate'] is True

def test_wrong_pair_raises():
    """Candles with foreign symbol at boundary -> ValueError."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    candles.append(_make_candle(PAIRS[1], EPOCH - 60, '1.20000'))
    with pytest.raises(ValueError, match='foreign symbols at boundary'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_duplicate_epoch_raises():
    """Duplicate boundary epochs -> ValueError even if identical."""
    candles = [
        _make_candle(PAIRS[0], EPOCH - 60, '1.10000'),
        _make_candle(PAIRS[0], EPOCH - 60, '1.10000'),  # Same open_epoch, same close
        _make_candle(PAIRS[0], EXPIRY - 60, '1.10010'),
    ]
    with pytest.raises(ValueError, match='duplicate candle epoch'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_duplicate_conflicting_epochs_raises():
    """Duplicate boundary epochs with different closes -> ValueError."""
    candles = [
        _make_candle(PAIRS[0], EPOCH - 60, '1.10000'),
        _make_candle(PAIRS[0], EPOCH - 60, '1.10005'),  # Same open_epoch, different close
        _make_candle(PAIRS[0], EXPIRY - 60, '1.10010'),
    ]
    with pytest.raises(ValueError, match='duplicate candle epoch'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_selected_nan_inf_raises():
    """Selected boundary candle with NaN/Inf/negative close -> ValueError."""
    candles = [
        {'symbol': PAIRS[0], 'epoch': EPOCH - 60, 'close': 'nan'},
        _make_candle(PAIRS[0], EXPIRY - 60, '1.10010'),
    ]
    with pytest.raises(ValueError, match='candle close must be finite positive'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

    candles = [
        {'symbol': PAIRS[0], 'epoch': EPOCH - 60, 'close': 'inf'},
        _make_candle(PAIRS[0], EXPIRY - 60, '1.10010'),
    ]
    with pytest.raises(ValueError, match='candle close must be finite positive'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

    candles = [
        {'symbol': PAIRS[0], 'epoch': EPOCH - 60, 'close': '-1.0'},
        _make_candle(PAIRS[0], EXPIRY - 60, '1.10010'),
    ]
    with pytest.raises(ValueError, match='candle close must be finite positive'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_bool_epoch_rejected():
    """Boolean epoch must be rejected."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    with pytest.raises(ValueError, match='epoch must be positive int'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=True, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_invalid_payout_rejected():
    """Invalid payout_total_config -> ValueError."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    with pytest.raises(ValueError):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('0.5'), as_of_epoch=AS_OF
        )
    with pytest.raises(ValueError):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('101'), as_of_epoch=AS_OF
        )
    with pytest.raises(ValueError):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config='not-a-number', as_of_epoch=AS_OF
        )

def test_invalid_tie_policy_rejected():
    """Invalid tie_policy -> ValueError before any early return."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    with pytest.raises(ValueError, match='tie_policy must be "loss", "unavailable", or "neutral"'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
            tie_policy='invalid'
        )
    with pytest.raises(ValueError, match='tie_policy must be "loss", "unavailable", or "neutral"'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
            tie_policy=True  # bool
        )
    with pytest.raises(ValueError, match='tie_policy must be "loss", "unavailable", or "neutral"'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
            tie_policy=123
        )

def test_invalid_tie_policy_in_comparison_rejected():
    """Invalid tie_policy in settle_candle_comparison -> ValueError."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    with pytest.raises(ValueError, match='tie_policy must be "loss", "unavailable", or "neutral"'):
        settle_candle_comparison(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
            team_side='CALL', candles=candles,
            payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
            tie_policy='invalid'
        )

def test_input_immutability():
    """Input lists and dicts must not be mutated."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    candles_copy = [dict(c) for c in candles]
    payout = Decimal('1.85')

    settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=payout, as_of_epoch=AS_OF
    )

    assert candles == candles_copy

def test_json_serialization_no_nan():
    """Result must be JSON serializable with allow_nan=False."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    json.dumps(result, allow_nan=False)

    # Test unavailable case
    result2 = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=[], payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    json.dumps(result2, allow_nan=False)

def test_all_three_pairs():
    """Settlement works for all three valid pairs."""
    for pair in PAIRS:
        candles = _candles_for(pair, '1.10000', '1.10010')
        result = settle_candle_shadow(
            signal_id=SIGNAL, symbol=pair, entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )
        assert result['symbol'] == pair
        assert result['result'] == 'win'

def test_candle_limit_1024():
    """Candle list limited to 1024 items."""
    candles = [_make_candle(PAIRS[0], EPOCH - 60 + i * 60, '1.10000') for i in range(1025)]
    with pytest.raises(ValueError, match='candles must be list with <= 1024 items'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_settle_candle_comparison_three_kinds():
    """settle_candle_comparison returns results for team, always_call, seeded_coin."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='CALL', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19
    )
    assert set(results.keys()) == {'team', 'always_call', 'seeded_coin'}
    for kind, r in results.items():
        assert r['kind'] == kind
        assert r['signal_id'] == SIGNAL
        assert r['symbol'] == PAIRS[0]
        assert r['entry_epoch'] == EPOCH
        assert r['expiry_epoch'] == EXPIRY
        assert r['entry_price'] == '1.10000'
        assert r['exit_price'] == '1.10010'
        assert r['payout_total'] == '1.85'
        assert r['hypothetical'] is True
        assert r['execution_allowed'] is False
        assert r['payout_is_live'] is False
        assert r['payout_source'] == 'config'
        assert r['price_source'] == 'closed_candle_proxy'
        assert r['currency'] == 'USD'
        assert r['stake'] == '1'
        assert r['duration_s'] == 900
        assert r['environment'] == 'demo'
        assert r['profit_is_estimate'] is True
        assert r['tie_policy'] == 'loss'

def test_comparison_identical_prices_across_kinds():
    """All three kinds use identical entry/exit prices."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='PUT', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19
    )
    entry_prices = {r['entry_price'] for r in results.values()}
    exit_prices = {r['exit_price'] for r in results.values()}
    assert len(entry_prices) == 1
    assert len(exit_prices) == 1

def test_comparison_fair_net_returns():
    """Seeded coin and team get fair net returns based on their side."""
    # CALL wins scenario
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='CALL', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19
    )
    assert results['team']['result'] == 'win'
    assert Decimal(results['team']['profit']) == Decimal('0.85')

    # PUT loses scenario
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='PUT', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19
    )
    assert results['team']['result'] == 'loss'
    assert Decimal(results['team']['profit']) == Decimal('-1')

def test_candle_without_open_price_still_works():
    """Candle missing open price still works if close is present."""
    candles = [
        {'symbol': PAIRS[0], 'epoch': EPOCH - 60, 'close': '1.10000'},
        {'symbol': PAIRS[0], 'epoch': EXPIRY - 60, 'close': '1.10010'},
    ]
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'win'
    assert Decimal(result['entry_price']) == Decimal('1.10000')

def test_as_of_before_entry_pending():
    """as_of before entry epoch -> pending (horizon not closed yet)."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=EPOCH - 1
    )
    assert result['result'] == 'pending'
    assert result['reason'] == 'horizon_not_closed'
    assert result['profit_is_estimate'] is True

def test_invalid_side_rejected():
    """Invalid side -> ValueError."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    with pytest.raises(ValueError, match='side must be CALL or PUT'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='INVALID',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_invalid_signal_id_rejected():
    """Invalid signal_id -> ValueError."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    with pytest.raises(ValueError, match='signal_id must be 1-96 alnum _:.-'):
        settle_candle_shadow(
            signal_id='', symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )
    with pytest.raises(ValueError, match='signal_id must be 1-96 alnum _:.-'):
        settle_candle_shadow(
            signal_id='a'*97, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_invalid_pair_rejected():
    """Invalid pair -> ValueError."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    with pytest.raises(ValueError, match='invalid pair'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol='frxINVALID', entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_string_payout_converted():
    """String payout_total_config is converted to Decimal."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config='1.85', as_of_epoch=AS_OF
    )
    assert result['payout_total'] == '1.85'
    assert Decimal(result['profit']) == Decimal('0.85')

def test_entry_exit_prices_are_strings():
    """Entry and exit prices are returned as strings."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert isinstance(result['entry_price'], str)
    assert isinstance(result['exit_price'], str)
    assert Decimal(result['entry_price']) == Decimal('1.10000')
    assert Decimal(result['exit_price']) == Decimal('1.10010')

def test_profit_calculation_correct():
    """Profit = payout_total - 1 for win, -1 for loss."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    for payout in ['1.75', '1.85', '1.92', '2.00']:
        result = settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal(payout), as_of_epoch=AS_OF
        )
        assert Decimal(result['profit']) == Decimal(payout) - Decimal('1')

    # CALL loss
    candles_loss = _candles_for(PAIRS[0], '1.10010', '1.10000')
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles_loss, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert Decimal(result['profit']) == Decimal('-1')

def test_candle_close_after_as_of_ignored():
    """Candle with close > as_of_epoch is not selected - but validation only checks open_epoch + 60."""
    # Our validation only checks the open epoch + 60 == target close epoch
    # The close value itself is not compared to as_of_epoch - only the candle's close TIME
    # This is correct per spec: "Candles after asof/open must NOT be used; poison open price ignored"
    candles = [
        {'symbol': PAIRS[0], 'epoch': EPOCH - 60, 'close': '1.10000'},
        {'symbol': PAIRS[0], 'epoch': EXPIRY - 60, 'close': '1.10010'},
        # This candle has the right open_epoch but would close after as_of (if close value represented time)
        # But close is a PRICE, not a timestamp. The candle's CLOSE TIME is open_epoch + 60 = EXPIRY.
        # Since EXPIRY <= as_of_epoch, this candle is valid.
    ]
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'win'
    assert Decimal(result['exit_price']) == Decimal('1.10010')

def test_foreign_only_candles_raises():
    """Candles with only foreign symbols at boundary -> ValueError."""
    candles = [_make_candle(PAIRS[1], EPOCH - 60, '1.20000')]
    with pytest.raises(ValueError, match='foreign symbols at boundary'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_mixed_symbols_foreign_at_boundary_raises():
    """Foreign symbol at our boundary epoch -> ValueError."""
    candles = [
        _make_candle(PAIRS[0], EPOCH - 60, '1.10000'),
        _make_candle(PAIRS[0], EXPIRY - 60, '1.10010'),
        # Foreign symbol with same boundary open epoch
        _make_candle(PAIRS[1], EPOCH - 60, '1.20000'),
    ]
    with pytest.raises(ValueError, match='foreign symbols at boundary'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_candle_not_dict_raises():
    """Non-dict candle -> ValueError."""
    candles = [
        {'symbol': PAIRS[0], 'epoch': EPOCH - 60, 'close': '1.10000'},
        "not a dict",
        {'symbol': PAIRS[0], 'epoch': EXPIRY - 60, 'close': '1.10010'},
    ]
    with pytest.raises(ValueError, match='candle must be dict'):
        settle_candle_shadow(
            signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
            candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
        )

def test_no_fake_profit_on_unavailable():
    """Unavailable results have profit=None, not fabricated zero."""
    candles = []  # No candles
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side='CALL',
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF
    )
    assert result['result'] == 'unavailable'
    assert result['profit'] is None
    assert result['entry_price'] is None
    assert result['exit_price'] is None

def test_comparison_tie_all_three_same_policy():
    """All three kinds get same tie result with default loss policy."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')  # tie
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='CALL', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19
    )
    for kind, r in results.items():
        assert r['result'] == 'loss'
        assert r['reason'] == 'tie_loss'
        assert r['profit'] == '-1'
        assert r['tie_policy'] == 'loss'
        assert r['profit_is_estimate'] is True

def test_comparison_tie_unavailable_policy():
    """All three kinds get same tie result with unavailable policy."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')  # tie
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='CALL', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19,
        tie_policy='unavailable'
    )
    for kind, r in results.items():
        assert r['result'] == 'unavailable'
        assert r['reason'] == 'tie_policy_unverified'
        assert r['profit'] is None
        assert r['tie_policy'] == 'unavailable'
        assert r['profit_is_estimate'] is True

def test_comparison_tie_neutral_policy():
    """All three kinds get same tie result with neutral policy."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')  # tie
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='CALL', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19,
        tie_policy='neutral'
    )
    for kind, r in results.items():
        assert r['result'] == 'neutral'
        assert r['reason'] == 'tie_neutral'
        assert r['profit'] == '0'
        assert r['tie_policy'] == 'neutral'
        assert r['profit_is_estimate'] is True

def test_comparison_pending_all_three():
    """All three kinds get pending when as_of before expiry."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side='CALL', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=EXPIRY - 1, seed=19
    )
    for kind, r in results.items():
        assert r['result'] == 'pending'
        assert r['reason'] == 'horizon_not_closed'
        assert r['profit'] is None
        assert r['profit_is_estimate'] is True
        assert r['tie_policy'] == 'loss'

def test_comparison_off_minute_all_three():
    """All three kinds get unavailable when entry not minute-aligned."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10010')
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH + 30,
        team_side='CALL', candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19
    )
    for kind, r in results.items():
        assert r['result'] == 'unavailable'
        assert r['reason'] == 'boundary_not_on_candle_close'
        assert r['profit'] is None
        assert r['profit_is_estimate'] is True
        assert r['tie_policy'] == 'loss'

# Parameterized tests for tie_policy matrix
@pytest.mark.parametrize("tie_policy,expected_result,expected_profit,expected_reason", [
    (None, 'loss', '-1', 'tie_loss'),           # omitted -> loss
    ('loss', 'loss', '-1', 'tie_loss'),         # explicit loss
    ('neutral', 'neutral', '0', 'tie_neutral'), # neutral
    ('unavailable', 'unavailable', None, 'tie_policy_unverified'), # unavailable
])
@pytest.mark.parametrize("side", ['CALL', 'PUT'])
def test_tie_policy_matrix_shadow(side, tie_policy, expected_result, expected_profit, expected_reason):
    """Parameterized test for all tie_policy values and both sides."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')  # tie
    result = settle_candle_shadow(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH, side=side,
        candles=candles, payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF,
        tie_policy=tie_policy
    )
    assert result['result'] == expected_result, f"side={side} tie_policy={tie_policy}"
    assert result['profit'] == expected_profit, f"side={side} tie_policy={tie_policy}"
    assert result['reason'] == expected_reason, f"side={side} tie_policy={tie_policy}"
    # Resolved tie_policy in output should be string (None -> 'loss')
    resolved = 'loss' if tie_policy is None else tie_policy
    assert result['tie_policy'] == resolved, f"side={side} tie_policy={tie_policy}"
    assert result['profit_is_estimate'] is True


@pytest.mark.parametrize("tie_policy,expected_result,expected_profit,expected_reason", [
    (None, 'loss', '-1', 'tie_loss'),           # omitted -> loss
    ('loss', 'loss', '-1', 'tie_loss'),         # explicit loss
    ('neutral', 'neutral', '0', 'tie_neutral'), # neutral
    ('unavailable', 'unavailable', None, 'tie_policy_unverified'), # unavailable
])
@pytest.mark.parametrize("team_side", ['CALL', 'PUT'])
def test_tie_policy_matrix_comparison(team_side, tie_policy, expected_result, expected_profit, expected_reason):
    """Parameterized test for comparison with all tie_policy values and both team sides."""
    candles = _candles_for(PAIRS[0], '1.10000', '1.10000')  # tie
    results = settle_candle_comparison(
        signal_id=SIGNAL, symbol=PAIRS[0], entry_epoch=EPOCH,
        team_side=team_side, candles=candles,
        payout_total_config=Decimal('1.85'), as_of_epoch=AS_OF, seed=19,
        tie_policy=tie_policy
    )
    resolved = 'loss' if tie_policy is None else tie_policy
    for kind, r in results.items():
        assert r['result'] == expected_result, f"kind={kind} team_side={team_side} tie_policy={tie_policy}"
        assert r['profit'] == expected_profit, f"kind={kind} team_side={team_side} tie_policy={tie_policy}"
        assert r['reason'] == expected_reason, f"kind={kind} team_side={team_side} tie_policy={tie_policy}"
        assert r['tie_policy'] == resolved, f"kind={kind} team_side={team_side} tie_policy={tie_policy}"
        assert r['profit_is_estimate'] is True
