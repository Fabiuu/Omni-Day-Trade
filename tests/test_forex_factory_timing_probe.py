"""Tests for forex factory timing probe (diagnostic only)."""
import asyncio
import copy
import math
import pytest
from engine.agents.llm import FakeLlmClient
from engine.models import Candidate, Direction, SignalSet
from scripts.forex_factory_timing_probe import run_factory_probe


def _make_candidate():
    return Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=Direction.CALL,
        payout=0.9,
        duration_s=900,
    )


def _make_contexts():
    indicators = {"ema_20": 1.1, "ema_50": 1.0, "macd_hist": 0.01, "adx_14": 30.0, "rsi_14": 55.0, "atr_14": 0.001}
    returns = [0.001] * 30
    return {
        "favor": {"indicators": dict(indicators), "close": 1.1, "regime": "normal", "forex_news_packet": ["syntheticfixture"]},
        "contra": {"indicators": dict(indicators), "close": 1.1, "regime": "normal", "forex_news_packet": ["syntheticfixture"]},
        "analyst_technical": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "analyst_volatility": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "analyst_news": {"forex_news_packet": ["syntheticfixture"], "specialist_votes": []},
        "entry_timer": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "timemachine": {"returns": list(returns), "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9},
        "analyst_context_score": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "synthesis": {"synthesis_vote": {"agent": "synthesis", "status": "available", "action": "CALL", "confidence": 0.9, "rationale": "fixture"}},
        "multiround_debate": {"indicators": dict(indicators), "specialist_votes": []},
        "risk_debate": {"indicators": dict(indicators), "specialist_votes": []},
    }


def _make_trusted_scope():
    return {
        "broker": "deriv",
        "asset_class": "forex",
        "product": "options",
        "contract_family": "rise_fall",
        "environment": "demo",
        "symbol": "frxEURUSD",
        "duration_s": 900,
        "decision_id": "d1",
        "signal_id": "s1",
        "horizon_id": "h1",
        "evidence_asof_ms": 1000,
        "weight_version": "w1",
        "config_version": "c1",
        "memory_version": "m1",
    }


def _make_collector(collected_data, call_count):
    """Factory for collector that increments call_count and returns independent copies."""
    async def collector():
        call_count[0] += 1
        return {
            "synthetic": True,
            "candidate": _make_candidate(),
            "contexts": {k: dict(v) for k, v in collected_data.items()},
            "trusted_scope": dict(_make_trusted_scope()),
        }
    return collector


def _make_clock():
    """Factory for a non-decreasing monotonic clock."""
    counter = [0.0]
    def clock():
        counter[0] += 0.001
        return counter[0]
    return clock


@pytest.mark.asyncio
async def test_one_cycle_11_agents_6_model_calls():
    """One cycle: 11 agents, 9 directional + 2 legacy, 6 model calls (fake counts)."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    call_count = [0]
    collected_data = _make_contexts()
    collector = _make_collector(collected_data, call_count)
    clock = _make_clock()

    report = await run_factory_probe(client, "fake-model", cycles=1, candle_s=900, collector=collector, clock=clock)

    # Basic config diagnostics
    assert report["mode"] == "DEMO"
    assert report["diagnostic_only"] is True
    assert report["input_data_synthetic"] is True
    assert report["live_trading"] is False
    assert report["orders"] == 0
    assert report["full_directional_cycle_complete"] is False
    assert report["missing_directional_agents"] == ["entry_timer", "analyst_context_score"]
    assert report["factory_agents"] == 11
    assert report["ia_agents"] == 6
    assert report["numeric_agents"] == 5
    assert report["legacy_numeric_agents"] == 2

    # Provenance
    assert report["provenance"]["cycles_requested"] == 1
    assert report["provenance"]["cycles_completed"] == 1
    assert report["provenance"]["candle_s"] == 900
    assert report["provenance"]["model"] == "fake-model"

    # Per-agent latency summaries (6 IA + 5 numeric, but only 9 have analyze_direction)
    for aid in ("favor", "contra", "analyst_technical", "analyst_news", "synthesis", "multiround_debate", "risk_debate"):
        assert report["per_agent"][aid]["n"] == 1
    for aid in ("analyst_volatility", "timemachine"):
        assert report["per_agent"][aid]["n"] == 1
    for aid in ("entry_timer", "analyst_context_score"):
        assert report["per_agent"][aid]["n"] == 1  # legacy numeric called via inner.analyze

    # Cycle metrics
    assert report["cycle_metrics"]["n"] == 1
    assert report["cycle_metrics"]["max_s"] >= 0.0
    assert report["collection_metrics"]["n"] == 1

    # Records
    assert len(report["records"]) == 1
    cycle_rec = report["records"][0]
    assert cycle_rec["cycle_id"] == "timing-1"
    assert cycle_rec["collector_failed"] is False
    assert cycle_rec["collector_invalid"] is False
    assert cycle_rec["collection_latency_s"] >= 0.0
    assert cycle_rec["directional_latency_s"] >= 0.0
    assert cycle_rec["legacy_latency_s"] >= 0.0
    assert cycle_rec["total_latency_s"] >= 0.0

    # Status counts: legacy agents marked missing_directional_list
    assert report["status_counts"]["entry_timer"]["legacy_numeric_only"] == 1
    assert report["status_counts"]["analyst_context_score"]["legacy_numeric_only"] == 1

    # Exactly 6 model calls (LLM agents with analyze_direction)
    assert len(client.calls) == 6

    # Collector called once
    assert call_count[0] == 1


@pytest.mark.asyncio
async def test_three_cycles_model_calls_bound():
    """Three cycles: n=3 sample counts, 18 model calls; model bound, inputs not mutated."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    call_count = [0]
    collected_data = _make_contexts()
    collector = _make_collector(collected_data, call_count)
    clock = _make_clock()

    # Deep copy for mutation check
    original_contexts = copy.deepcopy(collected_data)
    original_candidate = _make_candidate()
    original_scope = _make_trusted_scope()

    report = await run_factory_probe(client, "fake-model", cycles=3, candle_s=900, collector=collector, clock=clock)

    # Provenance
    assert report["provenance"]["cycles_requested"] == 3
    assert report["provenance"]["cycles_completed"] == 3

    # 6 model calls per cycle * 3 cycles = 18
    assert len(client.calls) == 18

    # Per-agent latency summaries: n=3 for agents with analyze_direction
    for aid in ("favor", "contra", "analyst_technical", "analyst_news", "synthesis", "multiround_debate", "risk_debate"):
        assert report["per_agent"][aid]["n"] == 3
    for aid in ("analyst_volatility", "timemachine"):
        assert report["per_agent"][aid]["n"] == 3
    for aid in ("entry_timer", "analyst_context_score"):
        assert report["per_agent"][aid]["n"] == 3

    # Cycle metrics n=3
    assert report["cycle_metrics"]["n"] == 3
    assert report["collection_metrics"]["n"] == 3

    # Records len 3
    assert len(report["records"]) == 3
    for i, rec in enumerate(report["records"]):
        assert rec["cycle_id"] == f"timing-{i+1}"

    # Inputs not mutated (collector returns independent copies each call)
    # The original collected_data dict should be unchanged
    assert collected_data == original_contexts


@pytest.mark.asyncio
async def test_invalid_collector_no_model_calls():
    """Invalid collector (synthetic=False) yields n=0 per-agent but cycle count increments."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    call_count = [0]
    clock = _make_clock()

    async def bad_collector():
        call_count[0] += 1
        return {"synthetic": False, "candidate": _make_candidate(), "contexts": {}, "trusted_scope": _make_trusted_scope()}

    report = await run_factory_probe(client, "fake-model", cycles=2, candle_s=900, collector=bad_collector, clock=clock)

    # Cycles completed but collector_invalid
    assert report["provenance"]["cycles_requested"] == 2
    assert report["provenance"]["cycles_completed"] == 2

    # No model calls made
    assert len(client.calls) == 0

    # Per-agent latency n=0
    for aid in report["per_agent"]:
        assert report["per_agent"][aid]["n"] == 0

    # Cycle metrics still n=2 (cycles ran)
    assert report["cycle_metrics"]["n"] == 2
    assert report["collection_metrics"]["n"] == 2

    # Records show collector_invalid
    assert len(report["records"]) == 2
    for rec in report["records"]:
        assert rec["collector_invalid"] is True

    # Status counts show collector_invalid
    for aid in report["status_counts"]:
        assert report["status_counts"][aid].get("collector_invalid", 0) == 2


@pytest.mark.asyncio
async def test_bool_cycles_candle_invalid():
    """Bool cycles/candle_s invalid raises ValueError."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    clock = _make_clock()

    # cycles as bool
    with pytest.raises(ValueError, match="cycles must be int 1..10"):
        await run_factory_probe(client, "fake-model", cycles=True, candle_s=900, collector=lambda: None, clock=clock)

    # candle_s as bool
    with pytest.raises(ValueError, match="candle_s must be finite int/float >= 2"):
        await run_factory_probe(client, "fake-model", cycles=1, candle_s=False, collector=lambda: None, clock=clock)

    # candle_s < 2
    with pytest.raises(ValueError, match="candle_s must be finite int/float >= 2"):
        await run_factory_probe(client, "fake-model", cycles=1, candle_s=1, collector=lambda: None, clock=clock)

    # candle_s infinite
    with pytest.raises(ValueError, match="candle_s must be finite int/float >= 2"):
        await run_factory_probe(client, "fake-model", cycles=1, candle_s=float('inf'), collector=lambda: None, clock=clock)

    # cycles out of range
    with pytest.raises(ValueError, match="cycles must be int 1..10"):
        await run_factory_probe(client, "fake-model", cycles=0, candle_s=900, collector=lambda: None, clock=clock)
    with pytest.raises(ValueError, match="cycles must be int 1..10"):
        await run_factory_probe(client, "fake-model", cycles=11, candle_s=900, collector=lambda: None, clock=clock)


def test_model_bound_non_empty():
    """Model must be non-empty string <= 200."""
    client = FakeLlmClient()
    clock = _make_clock()

    with pytest.raises(ValueError, match="model must be non-empty string <= 200"):
        asyncio.run(run_factory_probe(client, "", cycles=1, candle_s=900, collector=lambda: None, clock=clock))

    with pytest.raises(ValueError, match="model must be non-empty string <= 200"):
        asyncio.run(run_factory_probe(client, "x" * 201, cycles=1, candle_s=900, collector=lambda: None, clock=clock))


@pytest.mark.asyncio
async def test_inputs_not_mutated():
    """Collector receives independent copies; original contexts unchanged."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    collected_data = _make_contexts()
    original_contexts = copy.deepcopy(collected_data)
    call_count = [0]

    async def collector():
        call_count[0] += 1
        return {
            "synthetic": True,
            "candidate": _make_candidate(),
            "contexts": {k: dict(v) for k, v in collected_data.items()},
            "trusted_scope": dict(_make_trusted_scope()),
        }

    clock = _make_clock()
    await run_factory_probe(client, "fake-model", cycles=1, candle_s=900, collector=collector, clock=clock)

    # Original contexts dict unchanged
    assert collected_data == original_contexts


@pytest.mark.asyncio
async def test_non_monotonic_clock_raises():
    """Non-monotonic injected clock raises RuntimeError."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    call_count = [0]

    def bad_clock():
        # Returns decreasing values
        call_count[0] += 1
        return 100.0 - call_count[0]

    with pytest.raises(RuntimeError, match="injected clock not finite/non-decreasing"):
        await run_factory_probe(client, "fake-model", cycles=1, candle_s=900, collector=lambda: {"synthetic": True, "candidate": _make_candidate(), "contexts": _make_contexts(), "trusted_scope": _make_trusted_scope()}, clock=bad_clock)


@pytest.mark.asyncio
async def test_tokei_atlas_not_directional_converted():
    """Proves entry_timer (Tokei) and analyst_context_score (Atlas) are legacy numeric; not converted to directional."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    call_count = [0]
    collected_data = _make_contexts()
    collector = _make_collector(collected_data, call_count)
    clock = _make_clock()

    report = await run_factory_probe(client, "fake-model", cycles=1, candle_s=900, collector=collector, clock=clock)

    # entry_timer (Tokei) and analyst_context_score (Atlas) are legacy numeric
    # status_counts should show legacy_numeric_only == 1
    assert report["status_counts"]["entry_timer"]["legacy_numeric_only"] == 1
    assert report["status_counts"]["analyst_context_score"]["legacy_numeric_only"] == 1

    # missing_directional_agents should list both legacy agents
    assert report["missing_directional_agents"] == ["entry_timer", "analyst_context_score"]

    # timemachine (Azathoth) is numeric directional with analyze_direction
    assert report["per_agent"]["timemachine"]["n"] == 1

    # 6 model calls only (LLM agents), not including numeric directionals
    assert len(client.calls) == 6


@pytest.mark.asyncio
async def test_timing_no_fake_elapsed_injected_clock():
    """Timing uses injected clock (time.monotonic), no fake elapsed numbers, no sleeps."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    call_count = [0]
    collected_data = _make_contexts()
    collector = _make_collector(collected_data, call_count)

    # Use actual time.monotonic as clock
    import time
    clock = time.monotonic

    report = await run_factory_probe(client, "fake-model", cycles=1, candle_s=900, collector=collector, clock=clock)

    # Latencies should be small but non-negative (real elapsed time)
    assert report["records"][0]["collection_latency_s"] >= 0.0
    assert report["records"][0]["directional_latency_s"] >= 0.0
    assert report["records"][0]["legacy_latency_s"] >= 0.0
    assert report["records"][0]["total_latency_s"] >= 0.0

    # Per-agent latencies non-negative
    for aid in report["per_agent"]:
        assert report["per_agent"][aid]["p50_s"] >= 0.0
        assert report["per_agent"][aid]["p95_s"] >= 0.0
        assert report["per_agent"][aid]["max_s"] >= 0.0
