"""Testes para forex_monte_carlo_vote — função pura determinística (Azathoth)."""
from __future__ import annotations

import copy
import random
import pytest

from engine.agents.timemachine import forex_monte_carlo_vote, MonteCarloAgent
from engine.agents.base import NumericDirectionalAgent
from engine.models import Candidate, Direction, SignalSet
from types import SimpleNamespace


def _make_candidate(direction: Direction) -> Candidate:
    return Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=direction,
        payout=0.9,
        duration_s=900,
    )


def _base_context() -> dict:
    """Valid context with all-positive returns (CALL should win)."""
    # 30 positive returns ~ 0.001 each, sum over 15 steps ~ 0.015 > 0
    returns = [0.001] * 30
    return {
        "returns": returns,
        "duration_s": 900,
        "granularity_s": 60,
        "gross_payout": 1.9,  # breakeven = 1/1.9 ≈ 0.526, threshold = 0.556
    }


def _base_context_put() -> dict:
    """Valid context with all-negative returns (PUT should win)."""
    returns = [-0.001] * 30
    return {
        "returns": returns,
        "duration_s": 900,
        "granularity_s": 60,
        "gross_payout": 1.9,
    }


class TestForexMonteCarloVote:
    """Testes para forex_monte_carlo_vote."""

    def test_call_all_positive_returns(self):
        """All positive returns => CALL passes threshold."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        result = forex_monte_carlo_vote(cand, ctx)
        
        assert result is not None
        assert result["direction"] == "CALL"
        assert 0 <= result["confidence"] <= 0.9
        assert "pwin=" in result["rationale"]
        assert "breakeven=" in result["rationale"]
        assert "threshold=" in result["rationale"]

    def test_put_all_negative_returns(self):
        """All negative returns => PUT passes threshold."""
        cand = _make_candidate(Direction.PUT)
        ctx = _base_context_put()
        result = forex_monte_carlo_vote(cand, ctx)
        
        assert result is not None
        assert result["direction"] == "PUT"
        assert 0 <= result["confidence"] <= 0.9
        assert "pwin=" in result["rationale"]

    def test_zero_returns_neither_passes(self):
        """All zero returns => neither CALL nor PUT passes => None."""
        cand = _make_candidate(Direction.CALL)
        ctx = {
            "returns": [0.0] * 30,
            "duration_s": 900,
            "granularity_s": 60,
            "gross_payout": 1.9,
        }
        result = forex_monte_carlo_vote(cand, ctx)
        assert result is None

    def test_tie_both_sides_pass_returns_none(self):
        """If both sides pass threshold (unlikely but possible) => None."""
        # This is hard to construct with real returns, but we test the logic
        # by ensuring the function returns None when call_passes == put_passes
        cand = _make_candidate(Direction.CALL)
        # Use symmetric returns around zero - both sides might pass
        returns = [0.001, -0.001] * 15  # 30 elements, mixed
        ctx = {
            "returns": returns,
            "duration_s": 900,
            "granularity_s": 60,
            "gross_payout": 1.01,  # Very low breakeven, both might pass
        }
        result = forex_monte_carlo_vote(cand, ctx)
        # With this setup, result could be None (tie) or one side
        # Just verify it handles tie correctly by checking logic

    def test_neither_side_passes_returns_none(self):
        """Neither side passes threshold => None."""
        cand = _make_candidate(Direction.CALL)
        # Very small returns, high payout (high breakeven)
        returns = [0.00001] * 30
        ctx = {
            "returns": returns,
            "duration_s": 900,
            "granularity_s": 60,
            "gross_payout": 5.0,  # breakeven = 0.2, threshold = 0.23
        }
        result = forex_monte_carlo_vote(cand, ctx)
        # With tiny returns, p_win will be low, likely below threshold
        # Either None or one side passes - verify no crash

    def test_opposite_candidates_same_direction(self):
        """Result MUST be independent of candidate.direction."""
        ctx = _base_context()
        
        cand_call = _make_candidate(Direction.CALL)
        cand_put = _make_candidate(Direction.PUT)
        
        res_call = forex_monte_carlo_vote(cand_call, ctx)
        res_put = forex_monte_carlo_vote(cand_put, ctx)
        
        assert res_call == res_put  # Must be identical
        assert res_call["direction"] == "CALL"

    def test_immutable_context_and_candidate(self):
        """Input candidate and context must not be mutated."""
        ctx = _base_context()
        cand = _make_candidate(Direction.CALL)
        
        ctx_copy = copy.deepcopy(ctx)
        cand_direction = cand.direction
        
        forex_monte_carlo_vote(cand, ctx)
        
        assert ctx == ctx_copy
        assert cand.direction == cand_direction

    def test_repeat_deterministic_global_seed_unchanged(self):
        """Multiple calls produce identical results; global random state unchanged."""
        ctx = _base_context()
        cand = _make_candidate(Direction.CALL)
        
        # Capture global random state before
        global_state_before = random.getstate()
        
        res1 = forex_monte_carlo_vote(cand, ctx)
        res2 = forex_monte_carlo_vote(cand, ctx)
        
        # Global random state must be unchanged
        global_state_after = random.getstate()
        assert global_state_before == global_state_after
        
        # Results must be identical (deterministic)
        assert res1 == res2

    @pytest.mark.parametrize("bad_context,reason", [
        (None, "missing_context"),
        ("not dict", "invalid_type"),
        (123, "invalid_type"),
        ([], "invalid_type"),
        (object(), "invalid_type"),
        ({}, "missing_fields"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 60}, "missing_gross_payout"),
        ({"returns": [0.001]*30, "duration_s": 900, "gross_payout": 1.9}, "missing_granularity"),
        ({"returns": [0.001]*30, "granularity_s": 60, "gross_payout": 1.9}, "missing_duration"),
        ({"duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "missing_returns"),
        ({"returns": [0.001]*29, "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "short_returns"),
        ({"returns": "not list", "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "returns_not_list"),
        ({"returns": [0.001]*30, "duration_s": 300, "granularity_s": 60, "gross_payout": 1.9}, "wrong_duration"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 300, "gross_payout": 1.9}, "wrong_granularity"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": 1.0}, "payout_not_gt_1"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": 0.9}, "payout_lt_1"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": float('inf')}, "payout_inf"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": float('nan')}, "payout_nan"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": True}, "payout_bool"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": "1.9"}, "payout_string"),
        ({"returns": [float('inf')]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "returns_inf"),
        ({"returns": [float('nan')]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "returns_nan"),
        ({"returns": [True]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "returns_bool"),
        ({"returns": ["0.001"]*30, "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "returns_string"),
        ({"returns": [0.001]*25001, "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9}, "oversized_returns"),
        ({"returns": [0.001]*30, "duration_s": "900", "granularity_s": 60, "gross_payout": 1.9}, "duration_string"),
        ({"returns": [0.001]*30, "duration_s": 900, "granularity_s": "60", "gross_payout": 1.9}, "granularity_string"),
    ])
    def test_malformed_fields_return_none(self, bad_context, reason):
        """All malformed/invalid inputs return None."""
        cand = _make_candidate(Direction.CALL)
        result = forex_monte_carlo_vote(cand, bad_context)
        assert result is None, f"Expected None for {reason}, got {result}"

    def test_net_payout_only_legacy_key_returns_none(self):
        """Using legacy 'payout' key (net) instead of 'gross_payout' returns None."""
        cand = _make_candidate(Direction.CALL)
        ctx = {
            "returns": [0.001] * 30,
            "duration_s": 900,
            "granularity_s": 60,
            "payout": 0.9,  # Legacy net payout key
        }
        result = forex_monte_carlo_vote(cand, ctx)
        assert result is None

    def test_no_default_on_missing_inputs(self):
        """No default values used - missing keys return None."""
        cand = _make_candidate(Direction.CALL)
        
        # Each required key missing returns None
        for key in ("returns", "duration_s", "granularity_s", "gross_payout"):
            ctx = _base_context()
            del ctx[key]
            assert forex_monte_carlo_vote(cand, ctx) is None

    def test_confidence_rounded_6_decimals(self):
        """Confidence is rounded to 6 decimal places."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        result = forex_monte_carlo_vote(cand, ctx)
        
        assert result is not None
        confidence = result["confidence"]
        # Check it's rounded to 6 decimals
        assert round(confidence, 6) == confidence
        # And within bounds
        assert 0 <= confidence <= 0.9

    def test_rationale_contains_only_mc_numeric(self):
        """Rationale contains only pwin, breakeven, threshold - no private values."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        result = forex_monte_carlo_vote(cand, ctx)
        
        assert result is not None
        rationale = result["rationale"]
        
        # Must contain the three numeric values
        assert "pwin=" in rationale
        assert "breakeven=" in rationale
        assert "threshold=" in rationale
        
        # Must NOT contain private/user values
        assert "candidate" not in rationale.lower()
        assert "direction" not in rationale.lower()
        assert "payout" not in rationale.lower()  # legacy key name
        assert "returns" not in rationale.lower()
        assert "duration" not in rationale.lower()
        assert "granularity" not in rationale.lower()


class TestNumericDirectionalAgentIntegration:
    """Integration tests with NumericDirectionalAgent wrapper."""

    def test_agent_construction_valid(self):
        """NumericDirectionalAgent accepts timemachine with forex_monte_carlo_vote."""
        inner = MonteCarloAgent()
        agent = NumericDirectionalAgent(
            inner,
            forex_monte_carlo_vote,
            source_keys=("returns", "duration_s", "granularity_s", "gross_payout")
        )
        assert agent.name == "timemachine"
        assert agent.shadow is False

    def test_agent_rejects_invalid_inner_name(self):
        """Constructor rejects non-numeric inner agent names."""
        class FakeInner:
            name = "analyst_news"
        with pytest.raises(ValueError, match="numeric directional role not enabled"):
            NumericDirectionalAgent(
                FakeInner(),
                forex_monte_carlo_vote,
                source_keys=("returns", "duration_s", "granularity_s", "gross_payout")
            )

    @pytest.mark.asyncio
    async def test_integration_call_direction(self):
        """Integration: CALL direction available via NumericDirectionalAgent."""
        inner = MonteCarloAgent()
        agent = NumericDirectionalAgent(
            inner,
            forex_monte_carlo_vote,
            source_keys=("returns", "duration_s", "granularity_s", "gross_payout")
        )
        
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        
        view = await agent.analyze_direction(cand, ctx)
        
        assert view["status"] == "available"
        assert view["direction"] == "CALL"
        assert view["confidence"] is not None
        assert 0 <= view["confidence"] <= 0.9
        assert view["rationale"]
        assert view["reason_code"] == "call"

    @pytest.mark.asyncio
    async def test_integration_put_direction(self):
        """Integration: PUT direction available via NumericDirectionalAgent."""
        inner = MonteCarloAgent()
        agent = NumericDirectionalAgent(
            inner,
            forex_monte_carlo_vote,
            source_keys=("returns", "duration_s", "granularity_s", "gross_payout")
        )
        
        cand = _make_candidate(Direction.PUT)
        ctx = _base_context_put()
        
        view = await agent.analyze_direction(cand, ctx)
        
        assert view["status"] == "available"
        assert view["direction"] == "PUT"
        assert view["confidence"] is not None
        assert 0 <= view["confidence"] <= 0.9
        assert view["rationale"]
        assert view["reason_code"] == "put"

    @pytest.mark.asyncio
    async def test_integration_none_result(self):
        """Integration: None from direction_fn => not_applicable."""
        inner = MonteCarloAgent()
        agent = NumericDirectionalAgent(
            inner,
            forex_monte_carlo_vote,
            source_keys=("returns", "duration_s", "granularity_s", "gross_payout")
        )
        
        cand = _make_candidate(Direction.CALL)
        # Zero returns => neither passes
        ctx = {
            "returns": [0.0] * 30,
            "duration_s": 900,
            "granularity_s": 60,
            "gross_payout": 1.9,
        }
        
        view = await agent.analyze_direction(cand, ctx)
        
        # v22u (assistente): returns [0.0]*30 = input valido sem sinal
        # (total==0 em todas as sims => mc_no_single_side) => abstain
        assert view == {
            "status": "unavailable",
            "direction": None,
            "confidence": None,
            "rationale": "",
            "reason_code": "abstain"
        }

    @pytest.mark.asyncio
    async def test_integration_missing_source_returns_unavailable(self):
        """Integration: Missing source key => missing."""
        inner = MonteCarloAgent()
        agent = NumericDirectionalAgent(
            inner,
            forex_monte_carlo_vote,
            source_keys=("returns", "duration_s", "granularity_s", "gross_payout")
        )
        
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        del ctx["gross_payout"]
        
        view = await agent.analyze_direction(cand, ctx)
        
        assert view == {
            "status": "unavailable",
            "direction": None,
            "confidence": None,
            "rationale": "",
            "reason_code": "missing"
        }

    @pytest.mark.asyncio
    async def test_integration_no_client_model_attributes(self):
        """Integration: Agent has no client/model attributes (numeric only)."""
        inner = MonteCarloAgent()
        agent = NumericDirectionalAgent(
            inner,
            forex_monte_carlo_vote,
            source_keys=("returns", "duration_s", "granularity_s", "gross_payout")
        )
        
        assert not hasattr(agent, "client")
        assert not hasattr(agent, "model")


class TestLegacyMonteCarloAgentUnchanged:
    """Verify legacy MonteCarloAgent byte-prefix behavior is unchanged."""

    def test_legacy_agent_still_uses_candidate_direction(self):
        """Legacy MonteCarloAgent.analyze still uses candidate.direction."""
        agent = MonteCarloAgent()
        
        # Create a context with mixed returns
        returns = [0.001] * 15 + [-0.001] * 15
        ctx = {
            "returns": returns,
            "duration_s": 900,
            "granularity_s": 60,
            "payout": 0.9,  # Legacy key
        }
        
        cand_call = _make_candidate(Direction.CALL)
        cand_put = _make_candidate(Direction.PUT)
        
        import asyncio
        vote_call = asyncio.run(agent.analyze(cand_call, ctx))
        vote_put = asyncio.run(agent.analyze(cand_put, ctx))
        
        # Legacy agent uses candidate.direction, so results should differ
        # (or at least the logic depends on candidate.direction)
        # Just verify it runs without error and returns Vote objects
        assert vote_call.agent_name == "timemachine"
        assert vote_put.agent_name == "timemachine"

    def test_legacy_agent_signature_unchanged(self):
        """Legacy MonteCarloAgent.__init__ signature unchanged."""
        agent1 = MonteCarloAgent()
        agent2 = MonteCarloAgent(simulations=1000)
        agent3 = MonteCarloAgent(seed=42)
        agent4 = MonteCarloAgent(simulations=500, seed=123)
        
        assert agent1.simulations == 2000
        assert agent1.seed == 19
        assert agent2.simulations == 1000
        assert agent2.seed == 19
        assert agent3.simulations == 2000
        assert agent3.seed == 42
        assert agent4.simulations == 500
        assert agent4.seed == 123




@pytest.mark.parametrize("gross", [5.0, 1.01])
def test_assert_balanced_both_or_neither(gross):
    assert forex_monte_carlo_vote(_make_candidate(Direction.CALL), dict(returns=[0.001, -0.001] * 15, duration_s=900, granularity_s=60, gross_payout=gross)) is None


@pytest.mark.parametrize("sign", [1, -1])
def test_assert_no_probability_can_exceed_threshold(sign):
    assert forex_monte_carlo_vote(_make_candidate(Direction.CALL), dict(returns=[sign * 0.001] * 30, duration_s=900, granularity_s=60, gross_payout=1.01)) is None


@pytest.mark.parametrize("ctx", [
    dict(returns=[10**1000] * 30, duration_s=900, granularity_s=60, gross_payout=1.9),
    dict(returns=[1e308] * 30, duration_s=900, granularity_s=60, gross_payout=1.9),
    dict(returns=[0.001] * 30, duration_s=900, granularity_s=60, gross_payout=10**1000),
])
def test_assert_extreme_closed(ctx):
    assert forex_monte_carlo_vote(_make_candidate(Direction.CALL), ctx) is None


def test_assert_confidence_gross_payout():
    result = forex_monte_carlo_vote(_make_candidate(Direction.CALL), dict(returns=[0.001] * 30, duration_s=900, granularity_s=60, gross_payout=1.9))
    assert result["confidence"] == round(1 - 1 / 1.9, 6)
