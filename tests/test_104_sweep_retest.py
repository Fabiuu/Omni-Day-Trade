"""Tests for sweep/retest observation detector (T104)."""
import pytest
from engine.signals.sweep_retest import (
    SweepRetestResult,
    SweepRetestEvent,
    detect_sweep_retests,
)
from engine.models import Candle


def make_candle(epoch: int, open_: float, high: float, low: float, close: float,
                symbol: str = "R_100", granularity: int = 60) -> Candle:
    return Candle(symbol, granularity, epoch, open_, high, low, close)


class TestConfigValidation:
    """Scalar config validation - must raise ValueError for bad config."""
    
    def test_current_epoch_bool_rejected(self):
        with pytest.raises(ValueError, match="non-negative integer"):
            detect_sweep_retests([], True, level=100.0, level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=5)
    
    def test_current_epoch_negative_rejected(self):
        with pytest.raises(ValueError, match="non-negative integer"):
            detect_sweep_retests([], -1, level=100.0, level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=5)
    
    def test_level_known_at_exceeds_current_epoch(self):
        with pytest.raises(ValueError, match="cannot exceed current_epoch"):
            detect_sweep_retests([], 100, level=100.0, level_known_at=200,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=5)
    
    def test_level_nan_rejected(self):
        with pytest.raises(ValueError, match="finite number"):
            detect_sweep_retests([], 100, level=float('nan'), level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=5)
    
    def test_level_inf_rejected(self):
        with pytest.raises(ValueError, match="finite number"):
            detect_sweep_retests([], 100, level=float('inf'), level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=5)
    
    def test_level_bool_rejected(self):
        with pytest.raises(ValueError, match="finite number"):
            detect_sweep_retests([], 100, level=True, level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=5)
    
    def test_tolerance_negative_rejected(self):
        with pytest.raises(ValueError, match="non-negative"):
            detect_sweep_retests([], 100, level=100.0, level_known_at=0,
                                 sweep_side="low", retest_tolerance=-0.1, max_retest_candles=5)
    
    def test_tolerance_nan_rejected(self):
        with pytest.raises(ValueError, match="finite non-negative"):
            detect_sweep_retests([], 100, level=100.0, level_known_at=0,
                                 sweep_side="low", retest_tolerance=float('nan'), max_retest_candles=5)
    
    def test_max_retest_candles_bool_rejected(self):
        with pytest.raises(ValueError, match="integer"):
            detect_sweep_retests([], 100, level=100.0, level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=True)
    
    def test_max_retest_candles_zero_rejected(self):
        with pytest.raises(ValueError, match="range 1..100"):
            detect_sweep_retests([], 100, level=100.0, level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=0)
    
    def test_max_retest_candles_101_rejected(self):
        with pytest.raises(ValueError, match="range 1..100"):
            detect_sweep_retests([], 100, level=100.0, level_known_at=0,
                                 sweep_side="low", retest_tolerance=0.1, max_retest_candles=101)
    
    def test_sweep_side_invalid_raises(self):
        with pytest.raises(ValueError, match="must be 'low' or 'high'"):
            detect_sweep_retests([], 100, level=100.0, level_known_at=0,
                                 sweep_side="invalid", retest_tolerance=0.1, max_retest_candles=5)
    
    def test_tolerance_band_overflow_raises(self):
        with pytest.raises(ValueError, match="overflow"):
            detect_sweep_retests([], 100, level=1e308, level_known_at=0,
                                 sweep_side="low", retest_tolerance=1e308, max_retest_candles=5)


class TestCandleValidation:
    """Candle metadata and OHLC validation."""
    
    def test_future_candle_ignored_no_ohlc_validation(self):
        """Future candles (epoch > current) skipped without OHLC validation."""
        candles = [
            make_candle(0, 100, 101, 99, 100),  # closed
            make_candle(200, 100, 101, 99, 100),  # future - bad OHLC but ignored
        ]
        res = detect_sweep_retests(candles, 100, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is True
    
    def test_incomplete_candle_ignored(self):
        """Incomplete candle (epoch+gran > current) skipped without OHLC validation."""
        candles = [
            make_candle(0, 100, 101, 99, 100),   # closed
            make_candle(90, 100, 101, 99, 100),   # incomplete (90+60=150 > 100)
        ]
        res = detect_sweep_retests(candles, 100, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is True
        assert len(res.events) == 0
    
    def test_mixed_symbols_rejected(self):
        candles = [
            make_candle(0, 100, 101, 99, 100, symbol="A"),
            make_candle(60, 100, 101, 99, 100, symbol="B"),
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "mixed symbols" in res.reason
    
    def test_mixed_granularity_rejected(self):
        candles = [
            make_candle(0, 100, 101, 99, 100, granularity=60),
            make_candle(60, 100, 101, 99, 100, granularity=300),
        ]
        res = detect_sweep_retests(candles, 400, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "mixed granularity" in res.reason
    
    def test_duplicate_epoch_rejected(self):
        candles = [
            make_candle(0, 100, 101, 99, 100),
            make_candle(0, 100, 101, 99, 100),  # duplicate
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "duplicate" in res.reason
    
    def test_non_chronological_rejected(self):
        candles = [
            make_candle(60, 100, 101, 99, 100),
            make_candle(0, 100, 101, 99, 100),  # out of order
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "non-chronological" in res.reason
    
    def test_gap_in_series_rejected(self):
        candles = [
            make_candle(0, 100, 101, 99, 100),
            make_candle(120, 100, 101, 99, 100),  # gap: expected 60
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "gap" in res.reason
    
    def test_nan_ohlc_rejected(self):
        candles = [make_candle(0, float('nan'), 101, 99, 100)]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "non-finite" in res.reason
    
    def test_ohlc_outside_range_rejected(self):
        candles = [make_candle(0, 100, 101, 99, 102)]  # close > high
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "OHLC outside" in res.reason
    
    def test_empty_selected_unavailable(self):
        candles = [make_candle(200, 100, 101, 99, 100)]  # all future
        res = detect_sweep_retests(candles, 100, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "no closed candles" in res.reason
    
    def test_max_5000_candles_limit(self):
        candles = [make_candle(i * 60, 100, 101, 99, 100) for i in range(5001)]
        res = detect_sweep_retests(candles, 5001 * 60, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
        assert "too many" in res.reason


class TestSweepRetestLogic:
    """Core sweep/retest detection logic."""
    
    def test_low_sweep_hand_example(self):
        """Low sweep: low < level, close > level; retest within band, close > level."""
        # level = 100, known_at = 0
        # candle 0: low=99.5 (<100), close=100.5 (>100) -> sweep
        # candle 1: low=99.8, high=100.2 (intersects [99.5,100.5]), close=100.1 (>100) -> retest
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),
            make_candle(60, 100.2, 100.5, 99.8, 100.1),
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is True
        assert len(res.events) == 1
        evt = res.events[0]
        assert evt.sweep_side == "low"
        assert evt.sweep_epoch == 0
        assert evt.retest_epoch == 60
        assert evt.level == 100.0
        assert evt.level_known_at == 0
    
    def test_high_sweep_hand_example(self):
        """High sweep: high > level, close < level; retest within band, close < level."""
        candles = [
            make_candle(0, 100, 100.5, 99, 99.5),   # high=100.5>100, close=99.5<100
            make_candle(60, 99.8, 100.2, 99.5, 99.9), # intersects [99.5,100.5], close=99.9<100
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="high", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is True
        assert len(res.events) == 1
        evt = res.events[0]
        assert evt.sweep_side == "high"
        assert evt.sweep_epoch == 0
        assert evt.retest_epoch == 60
    
    def test_equality_touch_no_sweep(self):
        """Touch at level (low==level or close==level) is NOT a sweep."""
        # low == level - not a sweep
        candles = [make_candle(0, 100, 101, 100.0, 100.5)]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 0
        
        # close == level - not a sweep
        candles = [make_candle(0, 100, 101, 99.5, 100.0)]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 0
        
        # high == level - not a sweep (high side)
        candles = [make_candle(0, 100, 100.0, 99, 99.5)]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="high", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 0
    
    def test_same_candle_retest_forbidden(self):
        """Retest must be on a LATER candle, not the sweep candle itself."""
        # Single candle that sweeps and would retest - should not count
        candles = [make_candle(0, 100, 101, 99.5, 100.1)]  # low<100, close>100, also in band
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 0  # No later candle for retest
    
    def test_earliest_matching_retest(self):
        """Earliest valid retest within window is chosen."""
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),   # sweep
            make_candle(60, 100.2, 100.5, 99.8, 100.1), # retest candidate 1
            make_candle(120, 100.1, 100.3, 99.9, 100.2), # retest candidate 2 (later)
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 1
        assert res.events[0].retest_epoch == 60  # earliest
    
    def test_timeout_no_retest(self):
        """Sweep expires after max_retest_candles without retest."""
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),   # sweep
            make_candle(60, 101, 102, 100.6, 101.5),  # no retest (above band)
            make_candle(120, 101, 102, 100.6, 101.5), # no retest
            make_candle(180, 101, 102, 100.6, 101.5), # no retest
        ]
        # max_retest_candles=2, so only candles at 60,120 checked; 180 is beyond
        res = detect_sweep_retests(candles, 300, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=2)
        assert len(res.events) == 0
        # After timeout, candle at 180 could start new sweep but doesn't
    
    def test_invalidation_intervening_close_crosses(self):
        """Intervening candle close crossing level against reclaim invalidates sweep."""
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),   # low sweep
            make_candle(60, 100.2, 100.5, 99.8, 99.9), # close=99.9 <= 100 -> invalidates
            make_candle(120, 100.2, 100.5, 99.8, 100.1), # would retest but sweep gone
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 0
    
    def test_no_overlap_duplicate_events(self):
        """Only earliest pending sweep; no overlapping duplicate events."""
        # Two sweeps close together, but only first can generate event
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),    # sweep 1
            make_candle(60, 100, 101, 99.5, 100.5),    # sweep 2 (while 1 pending)
            make_candle(120, 100.2, 100.5, 99.8, 100.1), # retest for sweep 1
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 1
        assert res.events[0].sweep_epoch == 0  # earliest sweep
    
    def test_resume_after_confirmation_next_candle(self):
        """After confirmation, resume scanning on NEXT candle (not reuse confirmation)."""
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),    # sweep 1
            make_candle(60, 100.2, 100.5, 99.8, 100.1), # retest confirms sweep 1
            make_candle(120, 100, 101, 99.5, 100.5),    # sweep 2 (new)
            make_candle(180, 100.2, 100.5, 99.8, 100.1), # retest confirms sweep 2
        ]
        res = detect_sweep_retests(candles, 300, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 2
        assert res.events[0].sweep_epoch == 0
        assert res.events[0].retest_epoch == 60
        assert res.events[1].sweep_epoch == 120
        assert res.events[1].retest_epoch == 180
    
    def test_new_excursion_while_pending_no_reset(self):
        """New excursion while sweep pending does not reset earliest or extend timeout."""
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),    # sweep 1 (earliest)
            make_candle(60, 100, 101, 99.5, 100.5),    # sweep 2 (ignored, pending exists)
            make_candle(120, 100.2, 100.5, 99.8, 100.1), # retest for sweep 1
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 1
        assert res.events[0].sweep_epoch == 0  # earliest retained
    
    def test_timeout_allows_new_sweep(self):
        """After timeout, current candle may start new sweep."""
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),     # sweep 1
            make_candle(60, 101, 102, 100.6, 101.5),    # no retest
            make_candle(120, 101, 102, 100.6, 101.5),   # no retest (timeout at max=2)
            make_candle(180, 100, 101, 99.5, 100.5),    # new sweep after timeout
            make_candle(240, 100.2, 100.5, 99.8, 100.1), # retest for sweep 2
        ]
        res = detect_sweep_retests(candles, 300, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=2)
        assert len(res.events) == 1
        assert res.events[0].sweep_epoch == 180
    
    def test_frozen_reference_known_at_causality(self):
        """Candles before level_known_at excluded from patterns but validated."""
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),   # before known_at - would sweep but excluded
            make_candle(60, 100, 101, 99.5, 100.5),   # at known_at=60 - eligible
            make_candle(120, 100.2, 100.5, 99.8, 100.1), # retest
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=60,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert len(res.events) == 1
        assert res.events[0].sweep_epoch == 60
        assert res.events[0].level_known_at == 60
    
    def test_future_incomplete_malformed_ohlc_ignored(self):
        from dataclasses import replace
        candles=[make_candle(0,100,101,99,100.5),make_candle(60,100.2,101,99.8,100.2)]
        expected=detect_sweep_retests(candles,150,level=100.,level_known_at=0,sweep_side='low',retest_tolerance=0.,max_retest_candles=2)
        incomplete=make_candle(120,float('nan'),float('inf'),None,False)
        future=replace(incomplete,epoch=1000,granularity_s=None)
        actual=detect_sweep_retests(candles+[incomplete,future],150,level=100.,level_known_at=0,sweep_side='low',retest_tolerance=0.,max_retest_candles=2)
        assert actual==expected and len(actual.events)==1

    def test_shuffled_duplicates_mixed_metadata_gap_invalid(self):
        """Shuffled, duplicates, mixed metadata, gap all make result unavailable."""
        # Shuffled
        candles = [make_candle(60, 100, 101, 99, 100), make_candle(0, 100, 101, 99, 100)]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is False
    
    def test_no_eligible_candles_after_known_at(self):
        """All candles before level_known_at -> available true, empty events."""
        candles = [make_candle(0, 100, 101, 99.5, 100.5)]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=100,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert res.available is True
        assert len(res.events) == 0
        assert "no eligible" in res.reason


class TestFrozenDataclasses:
    """Result and event dataclasses must be frozen (immutable)."""
    
    def test_result_frozen(self):
        res = SweepRetestResult(True, "ok", ())
        with pytest.raises(AttributeError):
            res.available = False
    
    def test_event_frozen(self):
        evt = SweepRetestEvent(100.0, "low", 0, 60, 60, 120, 0)
        with pytest.raises(AttributeError):
            evt.level = 200.0
    
    def test_events_tuple_immutable(self):
        evt = SweepRetestEvent(100.0, "low", 0, 60, 60, 120, 0)
        res = SweepRetestResult(True, "ok", (evt,))
        with pytest.raises(AttributeError):
            res.events[0].level = 200.0


class TestPrefixInvariance:
    """Prefix invariance: future/new candles don't change confirmed events."""
    
    def test_prefix_invariance(self):
        """Events confirmed with first N candles unchanged when more candles appended."""
        # First 3 candles produce one event
        candles_3 = [
            make_candle(0, 100, 101, 99.5, 100.5),
            make_candle(60, 100.2, 100.5, 99.8, 100.1),
            make_candle(120, 100, 101, 99.5, 100.5),
        ]
        res_3 = detect_sweep_retests(candles_3, 200, level=100.0, level_known_at=0,
                                     sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        
        # Add more candles
        candles_5 = candles_3 + [
            make_candle(180, 100.2, 100.5, 99.8, 100.1),
            make_candle(240, 100, 101, 99.5, 100.5),
        ]
        res_5 = detect_sweep_retests(candles_5, 300, level=100.0, level_known_at=0,
                                     sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        
        # First event should be identical
        assert len(res_3.events) == 1
        assert len(res_5.events) >= 1
        assert res_3.events[0].sweep_epoch == res_5.events[0].sweep_epoch
        assert res_3.events[0].retest_epoch == res_5.events[0].retest_epoch
        assert res_3.events[0].level == res_5.events[0].level
        assert res_3.events[0].sweep_side == res_5.events[0].sweep_side


class TestResultStructure:
    """Verify result structure and shadow_only/calibrated defaults."""
    
    def test_result_fields_present(self):
        candles = [make_candle(0, 100, 101, 99.5, 100.5)]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        assert hasattr(res, 'available')
        assert hasattr(res, 'reason')
        assert hasattr(res, 'events')
        assert hasattr(res, 'shadow_only')
        assert hasattr(res, 'calibrated')
        assert res.shadow_only is True
        assert res.calibrated is False
    
    def test_event_fields_present(self):
        candles = [
            make_candle(0, 100, 101, 99.5, 100.5),
            make_candle(60, 100.2, 100.5, 99.8, 100.1),
        ]
        res = detect_sweep_retests(candles, 200, level=100.0, level_known_at=0,
                                   sweep_side="low", retest_tolerance=0.5, max_retest_candles=5)
        evt = res.events[0]
        assert evt.level == 100.0
        assert evt.sweep_side == "low"
        assert evt.sweep_epoch == 0
        assert evt.sweep_confirmed_at == 60
        assert evt.retest_epoch == 60
        assert evt.retest_confirmed_at == 120
        assert evt.level_known_at == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

@pytest.mark.parametrize('side',['low','high'])
def test_all_prefixes_preserve_confirmed_events(side):
    # Explicit fixed historical level, no recomputation of it from future candles.
    import random
    randomizer=random.Random(104)
    candles=[]
    for index in range(80):
        close=randomizer.choice([99.,100.,101.])
        candles.append(make_candle(index*60,close,close+1.,close-1.,close))
    full=detect_sweep_retests(candles,4800,level=100.,level_known_at=120,sweep_side=side,retest_tolerance=0.,max_retest_candles=3)
    assert full.available
    for size in range(1,81):
        current=max(120,size*60)
        prefix=detect_sweep_retests(candles[:size],current,level=100.,level_known_at=120,sweep_side=side,retest_tolerance=0.,max_retest_candles=3)
        assert prefix.available
        assert prefix.events==tuple(e for e in full.events if e.retest_confirmed_at<=current)
        assert all(a.retest_epoch<b.sweep_epoch for a,b in zip(prefix.events,prefix.events[1:]))


@pytest.mark.parametrize('value',[None,True,'100',10**1000,float('nan'),float('inf')])
def test_independent_bad_level_types(value):
    with pytest.raises(ValueError):
        detect_sweep_retests([],200,level=value,level_known_at=0,sweep_side='low',retest_tolerance=0.,max_retest_candles=2)


def test_level_not_eligible_until_after_its_known_time():
    candles=[make_candle(0,100,101,99,100.5),make_candle(60,100.2,101,100,100.2)]
    result=detect_sweep_retests(candles,120,level=100.,level_known_at=1,sweep_side='low',retest_tolerance=0.,max_retest_candles=2)
    assert result.available and not result.events
