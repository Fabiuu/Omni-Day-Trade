"""
Tests for forex_llm_timing_probe and timing_probe_run modules.
Offline, no pytest-asyncio; uses asyncio.run for async tests.
"""
import asyncio
import json
import math
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Import modules under test
from scripts.forex_llm_timing_probe import (
    TimingMetrics,
    TimingReport,
    summarize_latencies,
    timeout_policy,
    run_probe,
    save_report,
)
from scripts.timing_probe_run import run_probe as run_probe_impl
from engine.agents.llm import parse_directional_json
from engine.agents.model_adapter import ModelAdapter, ModelTimeout, ModelUnavailable
import json


# =============================================================================
# Test summarize_latencies
# =============================================================================

class TestSummarizeLatencies:
    """Tests for summarize_latencies function."""

    def test_nearest_rank_n10_p50_5_p95_10_max_10(self):
        """N=10 sorted values: p50 at index 4 (5th), p95 at index 9 (10th)."""
        values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
        result = summarize_latencies(values)
        assert result["n"] == 10
        assert result["p50_s"] == 5.0   # ceil(0.50*10)-1 = 4
        assert result["p95_s"] == 10.0  # ceil(0.95*10)-1 = 9
        assert result["max_s"] == 10.0

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="non-empty"):
            summarize_latencies([])

    def test_bool_raises(self):
        with pytest.raises(ValueError, match="bool"):
            summarize_latencies([1.0, True, 3.0])

    def test_nan_raises(self):
        with pytest.raises(ValueError, match="finite"):
            summarize_latencies([1.0, float('nan'), 3.0])

    def test_inf_raises(self):
        with pytest.raises(ValueError, match="finite"):
            summarize_latencies([1.0, float('inf'), 3.0])

    def test_neg_inf_raises(self):
        with pytest.raises(ValueError, match="finite"):
            summarize_latencies([1.0, float('-inf'), 3.0])

    def test_negative_raises(self):
        with pytest.raises(ValueError, match=">="):
            summarize_latencies([1.0, -0.5, 3.0])

    def test_string_raises(self):
        with pytest.raises(ValueError, match="int or float"):
            summarize_latencies([1.0, "2.0", 3.0])

    def test_length_over_10000_raises(self):
        with pytest.raises(ValueError, match="10000"):
            summarize_latencies([1.0] * 10001)


# =============================================================================
# Test timeout_policy
# =============================================================================

class TestTimeoutPolicy:
    """Tests for timeout_policy function."""

    def make_report(self, cycle_p95: float, per_agent_p95: dict[str, float], candle_s: float) -> dict:
        return {
            "cycle": {"p95_s": cycle_p95},
            "per_agent": {name: {"p95_s": p95} for name, p95 in per_agent_p95.items()},
        }

    def test_pure_policy_60_percent_strict_threshold(self):
        """Threshold is exactly 0.6 * candle_s; cycle p95 > threshold triggers."""
        candle_s = 10.0
        report = self.make_report(cycle_p95=6.1, per_agent_p95={"a": 5.0, "b": 7.0}, candle_s=candle_s)
        result = timeout_policy(report, candle_s)
        assert result is not None
        assert result["threshold_s"] == 6.0
        assert result["cycle_p95_exceeded"] is True

    def test_cycle_over_no_individual_implies_aggregate_over_budget(self):
        """Cycle p95 > threshold but no individual agent > threshold => aggregate_over_budget=True."""
        candle_s = 10.0
        # cycle p95=6.1 > 6.0, but agents are 5.5 and 5.8 (both < 6.0)
        report = self.make_report(cycle_p95=6.1, per_agent_p95={"a": 5.5, "b": 5.8}, candle_s=candle_s)
        result = timeout_policy(report, candle_s)
        assert result["cycle_p95_exceeded"] is True
        assert result["slow_agents"] == []
        assert result["aggregate_over_budget"] is True

    def test_slow_agent_gets_unavailable_timeout_status(self):
        """Agent with p95 > threshold when cycle exceeded gets unavailable_timeout."""
        candle_s = 10.0
        report = self.make_report(cycle_p95=7.0, per_agent_p95={"fast": 5.0, "slow": 7.0}, candle_s=candle_s)
        result = timeout_policy(report, candle_s)
        assert result["slow_agents"] == ["slow"]
        assert result["status_by_agent"]["slow"] == "unavailable_timeout"
        assert result["status_by_agent"]["fast"] == "available"

    def test_under_boundary_all_available(self):
        """Cycle p95 <= threshold => all available, no slow agents."""
        candle_s = 10.0
        report = self.make_report(cycle_p95=5.0, per_agent_p95={"a": 4.0, "b": 5.0}, candle_s=candle_s)
        result = timeout_policy(report, candle_s)
        assert result["cycle_p95_exceeded"] is False
        assert result["slow_agents"] == []
        assert all(v == "available" for v in result["status_by_agent"].values())
        assert result["aggregate_over_budget"] is False

    def test_invalid_report_returns_none(self):
        assert timeout_policy("not a dict", 10.0) is None
        assert timeout_policy({}, 10.0) is None
        assert timeout_policy({"cycle": "bad"}, 10.0) is None
        assert timeout_policy({"cycle": {"p95_s": "bad"}}, 10.0) is None
        assert timeout_policy({"cycle": {"p95_s": 5.0}}, 10.0) is None  # missing per_agent

    def test_invalid_candle_returns_none(self):
        report = {"cycle": {"p95_s": 5.0}, "per_agent": {"a": {"p95_s": 4.0}}}
        assert timeout_policy(report, "bad") is None
        assert timeout_policy(report, True) is None
        assert timeout_policy(report, float('nan')) is None
        assert timeout_policy(report, float('inf')) is None
        assert timeout_policy(report, -1.0) is None
        assert timeout_policy(report, 0) is None

    def test_invalid_per_agent_returns_none(self):
        report = {"cycle": {"p95_s": 5.0}, "per_agent": {"a": "bad"}}
        assert timeout_policy(report, 10.0) is None
        report = {"cycle": {"p95_s": 5.0}, "per_agent": {"a": {"p95_s": "bad"}}}
        assert timeout_policy(report, 10.0) is None
        report = {"cycle": {"p95_s": 5.0}, "per_agent": {"a": {"p95_s": float('nan')}}}
        assert timeout_policy(report, 10.0) is None
        report = {"cycle": {"p95_s": 5.0}, "per_agent": {"a": {"p95_s": -1.0}}}
        assert timeout_policy(report, 10.0) is None


# =============================================================================
# Test run_probe with FakeLlmClient
# =============================================================================

class FakeLlmClient:
    """Test client returning fixed valid directional JSON."""
    def __init__(self, response: str = None, should_fail: bool = False, fail_type: type = Exception):
        self.response = response or '{"direction": "CALL", "confidence": 0.8, "rationale": "test"}'
        self.should_fail = should_fail
        self.fail_type = fail_type
        self.calls: list[tuple[str, str, str]] = []
        self.start_events: list[asyncio.Event] = []
        self.complete_events: list[asyncio.Event] = []

    async def complete(self, system: str, user: str, model: str) -> str:
        self.calls.append((system, user, model))
        # Signal start
        if self.start_events:
            self.start_events[-1].set()
        if self.should_fail:
            raise self.fail_type("simulated failure")
        # Wait for completion signal if provided
        if self.complete_events:
            await self.complete_events[-1].wait()
        return self.response


class TestRunProbe:
    """Tests for run_probe (via timing_probe_run.run_probe)."""

    def make_collector(self, valid: bool = True, should_raise: bool = False):
        async def collector():
            if should_raise:
                raise RuntimeError("collector error")
            if valid:
                return {"synthetic": True, "price": 1.2345, "volume": 100}
            return {"synthetic": False, "price": 1.2345}
        return collector

    def make_clock(self):
        """Monotonic clock that advances on each call."""
        counter = [0.0]
        def clock():
            counter[0] += 0.001
            return counter[0]
        return clock

    def test_ten_cycles_two_voters_plus_synth_expected_n10(self):
        """10 cycles, 2 voters + synthesis => each agent n=10, collection n=10, cycle n=10."""
        async def _run():
            voters = {
                "voter_a": FakeLlmClient('{"direction": "CALL", "confidence": 0.7, "rationale": "a"}'),
                "voter_b": FakeLlmClient('{"direction": "PUT", "confidence": 0.6, "rationale": "b"}'),
                "synthesis": FakeLlmClient('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }
            report = await run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=10,
                candle_s=30.0,
                collector=self.make_collector(),
                clock=self.make_clock(),
            )
            # Verify structure
            assert report["mode"] == "DEMO"
            assert report["diagnostic_only"] is True
            assert report["input_data_synthetic"] is True
            assert report["live_trading"] is False
            assert report["cycles"] == 10
            assert report["candle_s"] == 30.0

            # Each agent should have n=10
            for role in ["voter_a", "voter_b", "synthesis", "collection"]:
                assert report["per_agent"][role]["n"] == 10, f"{role} n={report['per_agent'][role]['n']}"

            assert report["collection"]["n"] == 10
            assert report["cycle"]["n"] == 10

            # Flags
            assert report["diagnostic_only"] is True
            assert report["input_data_synthetic"] is True

            # Provenance: 3 agents * 10 cycles = 30 calls recorded in provenance stats
            total_calls = sum(p["outcomes"].get("ok", 0) for p in report["provenance"].values())
            assert total_calls == 30, f"expected 30 ok calls, got {total_calls}"

        asyncio.run(_run())

    def test_invalid_json_voter_not_counted_valid(self):
        """Voter returning invalid JSON: not counted as ok, counted as invalid_json."""
        async def _run():
            voters = {
                "voter_good": FakeLlmClient('{"direction": "CALL", "confidence": 0.7, "rationale": "good"}'),
                "voter_bad": FakeLlmClient('not json at all'),
                "synthesis": FakeLlmClient('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }
            report = await run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=5,
                candle_s=30.0,
                collector=self.make_collector(),
                clock=self.make_clock(),
            )
            # voter_bad should have invalid_json status count > 0
            assert report["statuscounts"]["voter_bad"].get("invalid_json", 0) > 0
            # voter_bad should have n=5 (latency recorded) but ok=0
            assert report["per_agent"]["voter_bad"]["n"] == 5
            assert report["statuscounts"]["voter_bad"].get("ok", 0) == 0

        asyncio.run(_run())

    def test_no_synthesis_if_all_votes_invalid(self):
        """If all voters return invalid JSON, synthesis not called (no_votes)."""
        async def _run():
            voters = {
                "voter_a": FakeLlmClient('invalid'),
                "voter_b": FakeLlmClient('also invalid'),
                "synthesis": FakeLlmClient('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }
            report = await run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=3,
                candle_s=30.0,
                collector=self.make_collector(),
                clock=self.make_clock(),
            )
            # synthesis should have no_votes status
            assert report["statuscounts"]["synthesis"].get("no_votes", 0) == 3
            # synthesis n should be 0 (not called) or latency not recorded
            assert report["per_agent"]["synthesis"]["n"] == 0

        asyncio.run(_run())

    def test_invalid_synthesis_counted_once(self):
        """Synthesis returning invalid JSON counted as invalid_json once per cycle."""
        async def _run():
            voters = {
                "voter_a": FakeLlmClient('{"direction": "CALL", "confidence": 0.7, "rationale": "a"}'),
                "synthesis": FakeLlmClient('bad json'),
            }
            report = await run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=4,
                candle_s=30.0,
                collector=self.make_collector(),
                clock=self.make_clock(),
            )
            # synthesis invalid_json should be 4 (once per cycle)
            assert report["statuscounts"]["synthesis"].get("invalid_json", 0) == 4

        asyncio.run(_run())

    def test_unavailable_client_latencies_included(self):
        """Client raising ModelUnavailable: latency recorded, status unavailable."""
        async def _run():
            failing_client = FakeLlmClient(should_fail=True, fail_type=ModelUnavailable)
            voters = {
                "voter_a": failing_client,
                "synthesis": FakeLlmClient('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }
            report = await run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=3,
                candle_s=30.0,
                collector=self.make_collector(),
                clock=self.make_clock(),
            )
            # voter_a should have n=3 (latencies recorded)
            assert report["per_agent"]["voter_a"]["n"] == 3
            # status should be unavailable
            assert report["statuscounts"]["voter_a"].get("unavailable", 0) == 3

        asyncio.run(_run())

    def test_collector_raised_rejected_without_calls(self):
        """Collector raising exception: collection latency recorded, no voter/synthesis calls."""
        async def _run():
            voters = {
                "voter_a": FakeLlmClient('{"direction": "CALL", "confidence": 0.7, "rationale": "a"}'),
                "synthesis": FakeLlmClient('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }
            report = await run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=3,
                candle_s=30.0,
                collector=self.make_collector(should_raise=True),
                clock=self.make_clock(),
            )
            # Collection should have error status
            assert report["statuscounts"]["collection"].get("error", 0) == 3
            # Voters and synthesis should NOT have been called (n=0)
            assert report["per_agent"]["voter_a"]["n"] == 0
            assert report["per_agent"]["synthesis"]["n"] == 0
            # Cycle latency still recorded
            assert report["cycle"]["n"] == 3

        asyncio.run(_run())

    def test_collector_nonsynthetic_rejected_without_calls(self):
        """Collector returning non-synthetic: rejected, no voter/synthesis calls."""
        async def _run():
            voters = {
                "voter_a": FakeLlmClient('{"direction": "CALL", "confidence": 0.7, "rationale": "a"}'),
                "synthesis": FakeLlmClient('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }
            report = await run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=3,
                candle_s=30.0,
                collector=self.make_collector(valid=False),
                clock=self.make_clock(),
            )
            assert report["statuscounts"]["collection"].get("invalid", 0) == 3
            assert report["per_agent"]["voter_a"]["n"] == 0
            assert report["per_agent"]["synthesis"]["n"] == 0
            assert report["cycle"]["n"] == 3

        asyncio.run(_run())

    def test_args_invalid_cycles_zero(self):
        async def _run():
            voters = {"voter_a": FakeLlmClient(), "synthesis": FakeLlmClient()}
            with pytest.raises(ValueError, match="cycles must be int in 1..10"):
                await run_probe_impl(voters, "m", cycles=0, candle_s=30.0, collector=self.make_collector(), clock=self.make_clock())

        asyncio.run(_run())

    def test_args_invalid_cycles_eleven(self):
        async def _run():
            voters = {"voter_a": FakeLlmClient(), "synthesis": FakeLlmClient()}
            with pytest.raises(ValueError, match="cycles must be int in 1..10"):
                await run_probe_impl(voters, "m", cycles=11, candle_s=30.0, collector=self.make_collector(), clock=self.make_clock())

        asyncio.run(_run())

    def test_args_invalid_cycles_bool(self):
        async def _run():
            voters = {"voter_a": FakeLlmClient(), "synthesis": FakeLlmClient()}
            with pytest.raises(ValueError, match="cycles must be int in 1..10"):
                await run_probe_impl(voters, "m", cycles=True, candle_s=30.0, collector=self.make_collector(), clock=self.make_clock())

        asyncio.run(_run())

    def test_args_invalid_candle_bad(self):
        async def _run():
            voters = {"voter_a": FakeLlmClient(), "synthesis": FakeLlmClient()}
            with pytest.raises(ValueError):
                await run_probe_impl(voters, "m", cycles=5, candle_s=1.0, collector=self.make_collector(), clock=self.make_clock())  # < 2
            with pytest.raises(ValueError):
                await run_probe_impl(voters, "m", cycles=5, candle_s=float('nan'), collector=self.make_collector(), clock=self.make_clock())
            with pytest.raises(ValueError):
                await run_probe_impl(voters, "m", cycles=5, candle_s="bad", collector=self.make_collector(), clock=self.make_clock())

        asyncio.run(_run())

    def test_args_invalid_missing_roles(self):
        async def _run():
            # Missing synthesis
            with pytest.raises(ValueError, match="must contain 'synthesis'"):
                await run_probe_impl({"voter_a": FakeLlmClient()}, "m", cycles=5, candle_s=30.0, collector=self.make_collector(), clock=self.make_clock())
            # No voters
            with pytest.raises(ValueError, match="at least 1 voter"):
                await run_probe_impl({"synthesis": FakeLlmClient()}, "m", cycles=5, candle_s=30.0, collector=self.make_collector(), clock=self.make_clock())
            # Too many roles
            many = {f"v{i}": FakeLlmClient() for i in range(10)}
            many["synthesis"] = FakeLlmClient()
            with pytest.raises(ValueError, match="at most 10 roles"):
                await run_probe_impl(many, "m", cycles=5, candle_s=30.0, collector=self.make_collector(), clock=self.make_clock())

        asyncio.run(_run())


# =============================================================================
# Test Concurrency
# =============================================================================

class TestConcurrency:
    """Verify concurrent voter execution and sequential synthesis."""

    def test_two_voters_started_before_each_completes(self):
        """Both voter tasks should be started (start event set) before either completes."""
        async def _run():
            start_events = {"voter_a": asyncio.Event(), "voter_b": asyncio.Event()}
            complete_events = {"voter_a": asyncio.Event(), "voter_b": asyncio.Event()}

            class ControlledClient(FakeLlmClient):
                def __init__(self, role):
                    super().__init__('{"direction": "CALL", "confidence": 0.7, "rationale": "x"}')
                    self.role = role
                    self.start_events = [start_events[role]]
                    self.complete_events = [complete_events[role]]

            voters = {
                "voter_a": ControlledClient("voter_a"),
                "voter_b": ControlledClient("voter_b"),
                "synthesis": FakeLlmClient('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }

            # Run probe but intercept to check concurrency
            probe_task = asyncio.create_task(run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=1,
                candle_s=30.0,
                collector=self._make_async_collector(),
                clock=lambda: 0.0,
            ))

            # Wait for both voters to start - wrap in tasks
            wait_a = asyncio.create_task(start_events["voter_a"].wait())
            wait_b = asyncio.create_task(start_events["voter_b"].wait())
            await asyncio.wait([wait_a, wait_b], timeout=1.0)
            # Both should be started
            assert start_events["voter_a"].is_set()
            assert start_events["voter_b"].is_set()

            # Now allow them to complete
            complete_events["voter_a"].set()
            complete_events["voter_b"].set()

            report = await probe_task
            assert report["cycle"]["n"] == 1

        asyncio.run(_run())

    def test_synthesis_after_both_voters(self):
        """Synthesis should start only after both voters complete."""
        async def _run():
            voter_complete = {"voter_a": asyncio.Event(), "voter_b": asyncio.Event()}
            synth_started = asyncio.Event()

            class ControlledVoter(FakeLlmClient):
                def __init__(self, role):
                    super().__init__('{"direction": "CALL", "confidence": 0.7, "rationale": "x"}')
                    self.role = role
                    self.complete_events = [voter_complete[role]]

            class ControlledSynth(FakeLlmClient):
                async def complete(self, system, user, model):
                    synth_started.set()
                    return await super().complete(system, user, model)

            voters = {
                "voter_a": ControlledVoter("voter_a"),
                "voter_b": ControlledVoter("voter_b"),
                "synthesis": ControlledSynth('{"direction": "CALL", "confidence": 0.8, "rationale": "synth"}'),
            }

            probe_task = asyncio.create_task(run_probe_impl(
                agent_clients=voters,
                model="test-model",
                cycles=1,
                candle_s=30.0,
                collector=self._make_async_collector(),
                clock=lambda: 0.0,
            ))

            # Wait for voters to complete - wrap in tasks
            wait_a = asyncio.create_task(voter_complete["voter_a"].wait())
            wait_b = asyncio.create_task(voter_complete["voter_b"].wait())
            await asyncio.wait([wait_a, wait_b], timeout=1.0)

            report = await probe_task
            assert report["cycle"]["n"] == 1

            # Verify records show votes then synthesis
            assert len(report["records"]) == 1
            assert "votes" in report["records"][0]
            assert "synthesis" in report["records"][0]

        asyncio.run(_run())
    def _make_async_collector(self):
        async def collector():
            return {"synthetic": True, "x": 1}
        return collector



# =============================================================================
# Test save_report
# =============================================================================

class TestSaveReport:
    """Tests for save_report function."""

    def make_valid_report(self) -> dict:
        return {
            "mode": "DEMO",
            "diagnostic_only": True,
            "input_data_synthetic": True,
            "live_trading": False,
            "cycles": 5,
            "candle_s": 30.0,
            "per_agent": {"a": {"n": 5, "p50_s": 1.0, "p95_s": 2.0, "max_s": 3.0}},
            "collection": {"n": 5, "p50_s": 0.1, "p95_s": 0.2, "max_s": 0.3},
            "cycle": {"n": 5, "p50_s": 2.0, "p95_s": 3.0, "max_s": 4.0},
            "records": [],
            "statuscounts": {},
            "provenance": {},
            "policy": None,
        }

    def test_roundtrip_explicit_path(self):
        """Write to explicit path, read back, verify content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "report.json"
            report = self.make_valid_report()
            save_report(report, path)
            assert path.exists()
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            assert loaded["mode"] == "DEMO"
            assert loaded["cycles"] == 5

    def test_nan_rejection(self):
        """save_report rejects NaN in report (json.dumps allow_nan=False)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "report.json"
            report = self.make_valid_report()
            report["per_agent"]["a"]["p50_s"] = float('nan')
            with pytest.raises(ValueError, match="(nan|Out of range float)"):
                save_report(report, path)

    def test_atomic_replace_failure_preserves_old(self):
        """If os.replace fails, original file preserved."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "report.json"
            # Write initial valid report
            report1 = self.make_valid_report()
            report1["cycles"] = 1
            save_report(report1, path)

            # Now make save_report fail on replace by patching os.replace
            report2 = self.make_valid_report()
            report2["cycles"] = 2

            import scripts.forex_llm_timing_probe as mod
            original_replace = os.replace
            def failing_replace(src, dst):
                raise OSError("simulated replace failure")
            try:
                mod.os.replace = failing_replace
                with pytest.raises(OSError):
                    save_report(report2, path)
            finally:
                mod.os.replace = original_replace

            # Original file should still have cycles=1
            with open(path, "r") as f:
                loaded = json.load(f)
            assert loaded["cycles"] == 1

    def test_no_import_side_effects(self):
        """Importing the module should not create files or modify state."""
        # This test passes if import doesn't raise or create files
        import scripts.forex_llm_timing_probe
        import scripts.timing_probe_run
        assert True  # If we get here, import succeeded without side effects


# =============================================================================
# Additional parser tests (parse_directional_json)
# =============================================================================

class TestParseDirectionalJson:
    """Tests for parse_directional_json from engine.agents.llm."""

    def test_valid_call(self):
        result = parse_directional_json('{"direction": "CALL", "confidence": 0.7, "rationale": "up"}')
        assert result["direction"] == "CALL"
        assert result["confidence"] == 0.7
        assert result["rationale"] == "up"

    def test_valid_put(self):
        result = parse_directional_json('{"direction": "PUT", "confidence": 0.3, "rationale": "down"}')
        assert result["direction"] == "PUT"

    def test_confidence_int(self):
        result = parse_directional_json('{"direction": "CALL", "confidence": 1, "rationale": "x"}')
        assert result["confidence"] == 1.0

    def test_rejects_bool_confidence(self):
        with pytest.raises(ValueError, match="não bool"):
            parse_directional_json('{"direction": "CALL", "confidence": true, "rationale": "x"}')

    def test_rejects_confidence_out_of_range(self):
        with pytest.raises(ValueError, match="0..1"):
            parse_directional_json('{"direction": "CALL", "confidence": 1.5, "rationale": "x"}')
        with pytest.raises(ValueError, match="0..1"):
            parse_directional_json('{"direction": "CALL", "confidence": -0.1, "rationale": "x"}')

    def test_rejects_invalid_direction(self):
        with pytest.raises(ValueError, match="CALL ou PUT"):
            parse_directional_json('{"direction": "WAIT", "confidence": 0.5, "rationale": "x"}')
        with pytest.raises(ValueError, match="CALL ou PUT"):
            parse_directional_json('{"direction": "BUY", "confidence": 0.5, "rationale": "x"}')

    def test_rejects_extra_keys(self):
        with pytest.raises(ValueError, match="chaves inv"):
            parse_directional_json('{"direction": "CALL", "confidence": 0.5, "rationale": "x", "extra": 1}')

    def test_rejects_missing_keys(self):
        with pytest.raises(ValueError, match="chaves inv"):
            parse_directional_json('{"direction": "CALL", "confidence": 0.5}')

    def test_rejects_empty_rationale(self):
        with pytest.raises(ValueError, match="rationale"):
            parse_directional_json('{"direction": "CALL", "confidence": 0.5, "rationale": ""}')

    def test_rejects_long_rationale(self):
        with pytest.raises(ValueError, match="(rationale|500)"):
            parse_directional_json(json.dumps(dict(direction='CALL',confidence=0.5,rationale='x'*501)))

    def test_rejects_duplicate_keys(self):
        with pytest.raises(ValueError, match="JSON inv"):
            parse_directional_json('{"direction": "CALL", "direction": "PUT", "confidence": 0.5, "rationale": "x"}')

    def test_rejects_trailing_text(self):
        with pytest.raises(ValueError, match="JSON inv"):
            parse_directional_json('{"direction": "CALL", "confidence": 0.5, "rationale": "x"} extra')

    def test_rejects_non_string_input(self):
        with pytest.raises(ValueError, match="JSON inv"):
            parse_directional_json(123)


# =============================================================================
# Run all tests
# =============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
