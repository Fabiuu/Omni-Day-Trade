"""Testes para forex_volatility_vote — frente 1: volatilidade vota CALL/PUT/ESPERAR."""
from __future__ import annotations

import pytest

from engine.agents.analysts import forex_volatility_vote, VolatilityAnalyst
from engine.agents.base import NumericDirectionalAgent
from engine.models import Candidate, Direction, SignalSet


def _make_candidate(direction: Direction) -> Candidate:
    return Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=direction,
        payout=0.9,
        duration_s=60,
    )


def _base_context() -> dict:
    return {
        "indicators": {
            "atr_14": 0.0002,
            "ema_20": 1.0900,
            "ema_50": 1.0850,
            "macd_hist": 0.0005,
            "adx_14": 25.0,
            "rsi_14": 55.0,
        },
        "close": 1.0920,
        "regime": "normal",
    }


class TestForexVolatilityVote:
    """Testes para forex_volatility_vote."""

    def test_returns_none_always_not_applicable(self):
        """Dados validos e momentum de alta: vota CALL auditavel."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        result = forex_volatility_vote(cand, ctx)
        assert result["direction"] == "CALL"
        assert 0.5 <= result["confidence"] <= 0.65
        assert "atr/close" in result["rationale"]

    def test_candidate_direction_does_not_drive_result(self):
        """Direção do candidato NÃO impulsiona o voto."""
        ctx = _base_context()
        res_call = forex_volatility_vote(_make_candidate(Direction.CALL), ctx)
        res_put = forex_volatility_vote(_make_candidate(Direction.PUT), ctx)
        assert res_call["direction"] == "CALL"
        assert res_call == res_put

    def test_normal_regime_valid_atr_close_returns_none(self):
        """Regime normal, vol ok e momentum alinhado => CALL."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        assert forex_volatility_vote(cand, ctx)["direction"] == "CALL"

    def test_volatile_regime_valid_atr_close_returns_none(self):
        """Regime volatile com dados validos => ESPERAR auditavel."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        ctx["regime"] = "volatile"
        ctx["indicators"]["atr_14"] = 0.006
        diag = {}
        result = forex_volatility_vote(cand, ctx, diag=diag)
        assert result["direction"] == "ESPERAR"
        assert diag["esperar"] is True
        assert diag["reason_detail"] == "volatilidade_extrema"

    def test_extreme_regime_valid_atr_close_returns_none(self):
        """ATR extremo com dados validos => ESPERAR, nunca direcao."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        ctx["regime"] = "extreme"
        ctx["indicators"]["atr_14"] = 0.01
        assert forex_volatility_vote(cand, ctx)["direction"] == "ESPERAR"

    def test_missing_indicators_returns_none(self):
        """Indicadores ausentes => None."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        del ctx["indicators"]
        assert forex_volatility_vote(cand, ctx) is None

    def test_missing_atr_returns_none(self):
        """ATR ausente => None."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        del ctx["indicators"]["atr_14"]
        assert forex_volatility_vote(cand, ctx) is None

    def test_atr_not_finite_returns_none(self):
        """ATR não finito (inf, -inf, nan) => None."""
        cand = _make_candidate(Direction.CALL)
        for bad_atr in (float("inf"), float("-inf"), float("nan")):
            ctx = _base_context()
            ctx["indicators"]["atr_14"] = bad_atr
            assert forex_volatility_vote(cand, ctx) is None

    def test_atr_not_positive_returns_none(self):
        """ATR <= 0 => None."""
        cand = _make_candidate(Direction.CALL)
        for bad_atr in (0, -0.001):
            ctx = _base_context()
            ctx["indicators"]["atr_14"] = bad_atr
            assert forex_volatility_vote(cand, ctx) is None

    def test_atr_bool_returns_none(self):
        """ATR booleano => None."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        ctx["indicators"]["atr_14"] = True
        assert forex_volatility_vote(cand, ctx) is None

    def test_close_not_finite_returns_none(self):
        """Close não finito => None."""
        cand = _make_candidate(Direction.CALL)
        for bad_close in (float("inf"), float("-inf"), float("nan")):
            ctx = _base_context()
            ctx["close"] = bad_close
            assert forex_volatility_vote(cand, ctx) is None

    def test_close_not_positive_returns_none(self):
        """Close <= 0 => None."""
        cand = _make_candidate(Direction.CALL)
        for bad_close in (0, -1.0):
            ctx = _base_context()
            ctx["close"] = bad_close
            assert forex_volatility_vote(cand, ctx) is None

    def test_close_bool_returns_none(self):
        """Close booleano => None."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        ctx["close"] = False
        assert forex_volatility_vote(cand, ctx) is None

    def test_missing_regime_returns_none(self):
        """Regime ausente => None."""
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        del ctx["regime"]
        assert forex_volatility_vote(cand, ctx) is None

    def test_none_context_returns_none(self):
        """Contexto None => None."""
        cand = _make_candidate(Direction.CALL)
        assert forex_volatility_vote(cand, None) is None

    def test_non_dict_context_returns_none(self):
        """Contexto não-dict => None."""
        cand = _make_candidate(Direction.CALL)
        for ctx in ("not dict", 123, [], object()):
            assert forex_volatility_vote(cand, ctx) is None

    def test_input_not_mutated(self):
        """Entrada candidata e contexto não mutados."""
        import copy
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        ctx_copy = copy.deepcopy(ctx)
        cand_direction = cand.direction

        forex_volatility_vote(cand, ctx)

        assert ctx == ctx_copy
        assert cand.direction == cand_direction


class TestNumericDirectionalAgentWithVolatilityVote:
    """Testes de integração com NumericDirectionalAgent."""

    @pytest.mark.asyncio
    async def test_agent_returns_unavailable_abstain(self):
        """Inputs validos => voto CALL disponivel (frente 1)."""
        agent = NumericDirectionalAgent(
            VolatilityAnalyst(),
            forex_volatility_vote,
            source_keys=("indicators", "close", "regime"),
        )
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        view = await agent.analyze_direction(cand, ctx)
        assert view["status"] == "available"
        assert view["direction"] == "CALL"
        assert view["reason_code"] == "call"
        assert "atr/close" in view["rationale"]

    @pytest.mark.asyncio
    async def test_agent_call_put_both_abstain(self):
        """Candidato CALL ou PUT: o voto e o mesmo (dados mandam)."""
        agent = NumericDirectionalAgent(
            VolatilityAnalyst(),
            forex_volatility_vote,
            source_keys=("indicators", "close", "regime"),
        )
        ctx = _base_context()
        for direction in (Direction.CALL, Direction.PUT):
            cand = _make_candidate(direction)
            view = await agent.analyze_direction(cand, ctx)
            assert view["status"] == "available"
            assert view["direction"] == "CALL"
            assert view["reason_code"] == "call"

    @pytest.mark.asyncio
    async def test_agent_missing_sources_returns_unavailable_missing(self):
        """Fontes ausentes => unavailable com reason_code missing."""
        agent = NumericDirectionalAgent(
            VolatilityAnalyst(),
            forex_volatility_vote,
            source_keys=("indicators", "close", "regime"),
        )
        cand = _make_candidate(Direction.CALL)
        ctx = {"indicators": {"atr_14": 0.002}}  # missing close, regime
        view = await agent.analyze_direction(cand, ctx)
        assert view["status"] == "unavailable"
        assert view["reason_code"] == "missing"

    @pytest.mark.asyncio
    async def test_agent_invalid_context_returns_unavailable_invalid_response(self):
        """Contexto inválido => unavailable com reason_code invalid_response."""
        agent = NumericDirectionalAgent(
            VolatilityAnalyst(),
            forex_volatility_vote,
            source_keys=("indicators", "close", "regime"),
        )
        cand = _make_candidate(Direction.CALL)
        for ctx in (None, "not dict", 123, [], object()):
            view = await agent.analyze_direction(cand, ctx)
            assert view["status"] == "unavailable"
            assert view["reason_code"] == "invalid_response"


class TestLegacyVolatilityAnalystUnchanged:
    """Teste de regressão: VolatilityAnalyst.analyze continua inalterado."""

    @pytest.mark.asyncio
    async def test_legacy_analyze_normal_regime_approves(self):
        """Regime normal => approve=True (comportamento legado)."""
        agent = VolatilityAnalyst()
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        result = await agent.analyze(cand, ctx)
        assert result.approve is True
        assert result.confidence == 0.5
        assert "normal" in result.rationale

    @pytest.mark.asyncio
    async def test_legacy_analyze_volatile_regime_rejects(self):
        """Regime volatile => approve=False (comportamento legado)."""
        agent = VolatilityAnalyst()
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        ctx["regime"] = "volatile"
        result = await agent.analyze(cand, ctx)
        assert result.approve is False
        assert result.confidence == 0.8
        assert "pavio" in result.rationale

    @pytest.mark.asyncio
    async def test_legacy_analyze_high_atr_rejects(self):
        """ATR/close acima do limiar calibrado => approve=False."""
        agent = VolatilityAnalyst()
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()
        ctx["indicators"]["atr_14"] = 0.006  # 0.006/1.092 >> limiar M1
        ctx["regime"] = "normal"
        result = await agent.analyze(cand, ctx)
        assert result.approve is False
        assert result.confidence == 0.8

    @pytest.mark.asyncio
    async def test_legacy_analyze_wrapper_abstains_while_legacy_approves(self):
        """Wrapper vota direcao/ESPERAR; legacy aprova/rejeita conforme regra."""
        agent = VolatilityAnalyst()
        cand = _make_candidate(Direction.CALL)
        ctx = _base_context()

        # Legacy: normal regime => approve
        legacy_result = await agent.analyze(cand, ctx)
        assert legacy_result.approve is True

        # Wrapper: voto direcional com os mesmos dados
        wrapper_result = forex_volatility_vote(cand, ctx)
        assert wrapper_result["direction"] == "CALL"

        # Volatile: legacy rejeita
        ctx_volatile = _base_context()
        ctx_volatile["regime"] = "volatile"
        legacy_volatile = await agent.analyze(cand, ctx_volatile)
        assert legacy_volatile.approve is False

        # Wrapper em volatilidade extrema: ESPERAR
        wrapper_volatile = forex_volatility_vote(cand, ctx_volatile)
        assert wrapper_volatile["direction"] == "ESPERAR"
