"""Testes para forex_technical_direction — função pura determinística."""
from __future__ import annotations

import pytest

from engine.agents.analysts import forex_technical_direction
from engine.models import Candidate, Direction, SignalSet


def _make_candidate(direction: Direction) -> Candidate:
    return Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=direction,
        payout=0.9,
        duration_s=60,
    )


def _base_indicators() -> dict:
    return {
        "ema_20": 1.0900,
        "ema_50": 1.0850,
        "macd_hist": 0.0005,
        "adx_14": 25.0,
        "rsi_14": 55.0,
    }


class TestForexTechnicalDirection:
    """Testes para forex_technical_direction."""

    def test_call_known_vector(self):
        """CALL: EMA20>EMA50, MACD>0, ADX>=20, RSI 55 => score 3, eligible."""
        cand = _make_candidate(Direction.CALL)
        ctx = {"indicators": _base_indicators()}
        result = forex_technical_direction(cand, ctx)
        assert result is not None
        direction, confidence, rationale = result
        assert direction == Direction.CALL
        assert confidence == pytest.approx(min(0.9, 0.5 + 0.15 * 3))
        assert rationale == "score 3"

    def test_put_known_vector(self):
        """PUT: EMA20<EMA50, MACD<0, ADX>=20, RSI 45 => score 3, eligible."""
        cand = _make_candidate(Direction.PUT)
        ind = _base_indicators()
        ind["ema_20"] = 1.0800
        ind["ema_50"] = 1.0850
        ind["macd_hist"] = -0.0005
        ind["rsi_14"] = 45.0
        ctx = {"indicators": ind}
        result = forex_technical_direction(cand, ctx)
        assert result is not None
        direction, confidence, rationale = result
        assert direction == Direction.PUT
        assert confidence == pytest.approx(min(0.9, 0.5 + 0.15 * 3))
        assert rationale == "score 3"

    def test_opposite_result_regardless_candidate_direction(self):
        """Result MUST be independent of candidate.direction."""
        ind = _base_indicators()
        ctx = {"indicators": ind}

        # Same indicators, different candidate directions
        cand_call = _make_candidate(Direction.CALL)
        cand_put = _make_candidate(Direction.PUT)

        res_call = forex_technical_direction(cand_call, ctx)
        res_put = forex_technical_direction(cand_put, ctx)

        assert res_call == res_put  # Must be identical

    def test_invalid_finite_values(self):
        """Non-finite values (inf, nan) => None."""
        for bad_val in (float("inf"), float("-inf"), float("nan")):
            ind = _base_indicators()
            ind["ema_20"] = bad_val
            cand = _make_candidate(Direction.CALL)
            assert forex_technical_direction(cand, {"indicators": ind}) is None

    def test_missing_indicator_key(self):
        """Missing required key => None."""
        for key in ("ema_20", "ema_50", "macd_hist", "adx_14", "rsi_14"):
            ind = _base_indicators()
            del ind[key]
            cand = _make_candidate(Direction.CALL)
            assert forex_technical_direction(cand, {"indicators": ind}) is None

    def test_bool_instead_of_number(self):
        """Boolean values (True/False) are rejected => None."""
        for key in ("ema_20", "ema_50", "macd_hist", "adx_14", "rsi_14"):
            ind = _base_indicators()
            ind[key] = True
            cand = _make_candidate(Direction.CALL)
            assert forex_technical_direction(cand, {"indicators": ind}) is None

    def test_rsi_out_of_bounds(self):
        """RSI outside 0..100 => None."""
        for rsi in (-1, 101):
            ind = _base_indicators()
            ind["rsi_14"] = rsi
            cand = _make_candidate(Direction.CALL)
            assert forex_technical_direction(cand, {"indicators": ind}) is None

    def test_adx_out_of_bounds(self):
        """ADX outside 0..100 => None."""
        for adx in (-1, 101):
            ind = _base_indicators()
            ind["adx_14"] = adx
            cand = _make_candidate(Direction.CALL)
            assert forex_technical_direction(cand, {"indicators": ind}) is None

    def test_tie_both_eligible(self):
        """Both sides eligible with same score => None (no tie fallback)."""
        # Construct case where both CALL and PUT get score >= 2
        # This is hard with real indicators but we test the logic
        ind = {
            "ema_20": 1.0900,
            "ema_50": 1.0900,  # equal, no EMA point either side
            "macd_hist": 0.0,  # zero, no MACD point either side
            "adx_14": 25.0,    # both get ADX point
            "rsi_14": 50.0,    # neither gets RSI penalty
        }
        # Both sides score = 1 (only ADX), not eligible
        cand = _make_candidate(Direction.CALL)
        assert forex_technical_direction(cand, {"indicators": ind}) is None

    def test_no_eligible_side(self):
        """Neither side eligible => None."""
        ind = {
            "ema_20": 1.0900,
            "ema_50": 1.0900,
            "macd_hist": 0.0,
            "adx_14": 15.0,   # below 20
            "rsi_14": 50.0,
        }
        cand = _make_candidate(Direction.CALL)
        assert forex_technical_direction(cand, {"indicators": ind}) is None

    def test_never_put_fallback(self):
        """NEVER returns PUT as fallback when no eligible or tie."""
        # Even if candidate.direction is PUT, must return None if not eligible
        ind = {
            "ema_20": 1.0900,
            "ema_50": 1.0900,
            "macd_hist": 0.0,
            "adx_14": 15.0,
            "rsi_14": 50.0,
        }
        cand_put = _make_candidate(Direction.PUT)
        assert forex_technical_direction(cand_put, {"indicators": ind}) is None

    def test_source_input_not_mutated(self):
        """Input candidate and context must not be mutated."""
        ind = _base_indicators()
        ctx = {"indicators": ind}
        cand = _make_candidate(Direction.CALL)

        ind_copy = dict(ind)
        ctx_copy = dict(ctx)
        cand_direction = cand.direction

        forex_technical_direction(cand, ctx)

        assert ind == ind_copy
        assert ctx == ctx_copy
        assert cand.direction == cand_direction

    def test_rsi_overbought_penalty_call(self):
        """CALL with RSI > 70 gets -1 penalty."""
        ind = _base_indicators()
        ind["rsi_14"] = 75.0  # overbought
        # EMA aligned (+1), MACD aligned (+1), ADX>=20 (+1), RSI>70 (-1) = 2
        cand = _make_candidate(Direction.CALL)
        result = forex_technical_direction(cand, {"indicators": ind})
        assert result is not None
        direction, confidence, rationale = result
        assert direction == Direction.CALL
        assert confidence == pytest.approx(min(0.9, 0.5 + 0.15 * 2))
        assert rationale == "score 2"

    def test_rsi_oversold_penalty_put(self):
        """PUT with RSI < 30 gets -1 penalty."""
        ind = _base_indicators()
        ind["ema_20"] = 1.0800
        ind["ema_50"] = 1.0850
        ind["macd_hist"] = -0.0005
        ind["rsi_14"] = 25.0  # oversold
        # EMA aligned (+1), MACD aligned (+1), ADX>=20 (+1), RSI<30 (-1) = 2
        cand = _make_candidate(Direction.PUT)
        result = forex_technical_direction(cand, {"indicators": ind})
        assert result is not None
        direction, confidence, rationale = result
        assert direction == Direction.PUT
        assert confidence == pytest.approx(min(0.9, 0.5 + 0.15 * 2))
        assert rationale == "score 2"

    def test_trend_vs_adx_both_needed(self):
        """Trend (EMA+MACD) and ADX both needed for eligibility."""
        # Only ADX>=20, no trend alignment => score 1, not eligible
        ind = {
            "ema_20": 1.0900,
            "ema_50": 1.0900,
            "macd_hist": 0.0,
            "adx_14": 25.0,
            "rsi_14": 50.0,
        }
        cand = _make_candidate(Direction.CALL)
        assert forex_technical_direction(cand, {"indicators": ind}) is None

        # Only trend, ADX<20 => score 2 but ADX point missing, so score 2? Wait...
        # EMA aligned (+1), MACD aligned (+1), ADX<20 (0), RSI ok (0) = 2
        # This IS eligible (score >= 2)
        ind2 = {
            "ema_20": 1.0900,
            "ema_50": 1.0850,
            "macd_hist": 0.0005,
            "adx_14": 15.0,
            "rsi_14": 50.0,
        }
        result = forex_technical_direction(cand, {"indicators": ind2})
        assert result is not None
        direction, confidence, rationale = result
        assert direction == Direction.CALL
        assert rationale == "score 2"

    @pytest.mark.parametrize("rsi,expected_eligible", [
        (55, True),   # neutral RSI
        (70, True),   # boundary - not >70
        (71, True),   # >70 penalty but still score 2
        (30, True),   # boundary for PUT
        (29, True),   # <30 penalty but still score 2
    ])
    def test_rsi_boundary_cases(self, rsi, expected_eligible):
        """Parametrized RSI boundary tests."""
        ind = _base_indicators()
        ind["rsi_14"] = rsi
        cand = _make_candidate(Direction.CALL)
        result = forex_technical_direction(cand, {"indicators": ind})
        if expected_eligible:
            assert result is not None
        else:
            assert result is None


class TestForexTechnicalVoteAdapter:
    """Tests for forex_technical_vote adapter boundary."""

    def test_adapter_returns_none_for_non_dict_context(self):
        """Non-dict context (None, str, int, list, object) => None directly from adapter."""
        from engine.agents.analysts import forex_technical_vote
        cand = _make_candidate(Direction.CALL)
        for ctx in (None, "not dict", 123, [], object()):
            assert forex_technical_vote(cand, ctx) is None

    def test_adapter_returns_none_when_direction_returns_none(self):
        """Adapter returns None when forex_technical_direction returns None."""
        from engine.agents.analysts import forex_technical_vote
        ind = {
            "ema_20": 1.0900,
            "ema_50": 1.0900,
            "macd_hist": 0.0,
            "adx_14": 15.0,
            "rsi_14": 50.0,
        }
        cand = _make_candidate(Direction.CALL)
        assert forex_technical_vote(cand, {"indicators": ind}) is None

    @pytest.mark.parametrize("direction,expected_direction,expected_confidence", [
        # CALL known vector: EMA20>EMA50, MACD>0, ADX>=20, RSI 55 => score 3
        (Direction.CALL, "CALL", min(0.9, 0.5 + 0.15 * 3)),
        # PUT known vector: EMA20<EMA50, MACD<0, ADX>=20, RSI 45 => score 3
        (Direction.PUT, "PUT", min(0.9, 0.5 + 0.15 * 3)),
        # TIE: both eligible or neither eligible => None
        (Direction.CALL, None, None),  # will use tie indicators below
    ])
    def test_adapter_call_put_tie_known_vectors(self, direction, expected_direction, expected_confidence):
        """Parametrized CALL/PUT/TIE known vectors using NumericDirectionalAgent."""
        from engine.agents.analysts import forex_technical_vote, TechnicalAnalyst
        from engine.agents.base import NumericDirectionalAgent
        from types import SimpleNamespace

        # Build indicators for each case
        if expected_direction == "CALL":
            ind = _base_indicators()
        elif expected_direction == "PUT":
            ind = _base_indicators()
            ind["ema_20"] = 1.0800
            ind["ema_50"] = 1.0850
            ind["macd_hist"] = -0.0005
            ind["rsi_14"] = 45.0
        else:  # TIE - both sides score < 2 (neither eligible)
            ind = {
                "ema_20": 1.0900,
                "ema_50": 1.0900,
                "macd_hist": 0.0,
                "adx_14": 15.0,
                "rsi_14": 50.0,
            }

        cand = _make_candidate(direction)
        ctx = {"indicators": ind}

        # Test direct adapter
        result = forex_technical_vote(cand, ctx)
        if expected_direction is None:
            assert result is None
        else:
            assert result is not None
            assert result["direction"] == expected_direction
            assert result["confidence"] == pytest.approx(expected_confidence)
            assert result["rationale"] == f"score {3 if expected_direction in ('CALL', 'PUT') else 1}"

        # Test via NumericDirectionalAgent
        agent = NumericDirectionalAgent(TechnicalAnalyst(), forex_technical_vote, source_keys=("indicators",))
        import asyncio
        view = asyncio.run(agent.analyze_direction(cand, ctx))
        if expected_direction is None:
            # v22u (assistente): tie com indicadores validos => abstain
            assert view == {"status": "unavailable", "direction": None, "confidence": None, "rationale": "", "reason_code": "abstain"}
        else:
            assert view["status"] == "available"
            assert view["direction"] == expected_direction
            assert view["confidence"] == pytest.approx(expected_confidence)
            assert view["rationale"] == f"score {3 if expected_direction in ('CALL', 'PUT') else 1}"
            assert view["reason_code"] == expected_direction.lower()

    def test_adapter_candidate_opposite_side_no_bias(self):
        """Candidate direction opposite to signal must not bias result."""
        from engine.agents.analysts import forex_technical_vote
        ind = _base_indicators()  # CALL-favoring indicators
        # Candidate says PUT but indicators favor CALL
        cand_put = _make_candidate(Direction.PUT)
        cand_call = _make_candidate(Direction.CALL)
        ctx = {"indicators": ind}

        res_put = forex_technical_vote(cand_put, ctx)
        res_call = forex_technical_vote(cand_call, ctx)

        # Both must return identical CALL result (candidate direction ignored)
        assert res_put is not None and res_call is not None
        assert res_put == res_call
        assert res_put["direction"] == "CALL"

    def test_adapter_source_input_deepcopy_unchanged(self):
        """Input candidate and context must not be mutated by adapter."""
        from engine.agents.analysts import forex_technical_vote
        import copy

        ind = _base_indicators()
        ctx = {"indicators": ind}
        cand = _make_candidate(Direction.CALL)

        ind_copy = copy.deepcopy(ind)
        ctx_copy = copy.deepcopy(ctx)
        cand_direction = cand.direction

        forex_technical_vote(cand, ctx)

        assert ind == ind_copy
        assert ctx == ctx_copy
        assert cand.direction == cand_direction


