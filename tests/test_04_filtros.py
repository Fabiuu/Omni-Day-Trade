from __future__ import annotations

import math

from engine.models import EconEvent, Regime, SignalSet
from engine.signals.filters import (
    break_even_win_rate,
    min_acceptable_payout,
    passes_gates,
)
from engine.data.news import EconomicCalendar


def test_minimum_payout_is_consistent_with_break_even_rate() -> None:
    payout = min_acceptable_payout()
    assert break_even_win_rate(payout) + 0.02 <= 0.60
    assert math.isclose(break_even_win_rate(payout) + 0.02, 0.60)


def test_payout_gate() -> None:
    signal = SignalSet(symbol="R_100", epoch=1, indicators={"rsi": 50.0}, regime=Regime.TREND)
    assert passes_gates(signal, 1.80, False) == (True, ["ok"])
    passed, reasons = passes_gates(signal, 1.50, False)
    assert not passed
    assert "payout abaixo do mínimo aceitável" in reasons


def test_sideways_news_and_nan_gates() -> None:
    signal = SignalSet(symbol="R_100", epoch=1, indicators={"rsi": math.nan}, regime=Regime.SIDEWAYS)
    passed, reasons = passes_gates(signal, 1.80, True)
    assert not passed
    assert len(reasons) == 3


def test_calendar_blackout_uses_high_impact_and_fifteen_minute_window() -> None:
    now = 1_800_000_000
    future_high = EconEvent(now + 10 * 60, "USD", "CPI", 5)
    future_low = EconEvent(now + 10 * 60, "USD", "Minor", 2)
    assert EconomicCalendar.is_blackout(now, [future_high])
    assert not EconomicCalendar.is_blackout(now, [future_low])
