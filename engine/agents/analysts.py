"""Analistas numéricos determinísticos em modo sombra."""
from __future__ import annotations

from engine.models import Candidate, Direction, Vote
from engine.signals.indicators import limiar_vol_extrema


class TechnicalAnalyst:
    name = "analyst_technical"
    shadow = True

    async def analyze(self, candidate: Candidate, context: dict) -> Vote:
        indicators = context["indicators"]
        direction = candidate.direction
        score = 0
        if ((direction == Direction.CALL and indicators["ema_20"] > indicators["ema_50"])
                or (direction == Direction.PUT and indicators["ema_20"] < indicators["ema_50"])):
            score += 1
        if ((direction == Direction.CALL and indicators["macd_hist"] > 0)
                or (direction == Direction.PUT and indicators["macd_hist"] < 0)):
            score += 1
        if indicators["adx_14"] >= 20:
            score += 1
        if ((direction == Direction.CALL and indicators["rsi_14"] > 70)
                or (direction == Direction.PUT and indicators["rsi_14"] < 30)):
            score -= 1
        approve = score >= 2
        measure = abs(score) if approve else max(-score, 0)
        confidence = min(0.9, 0.5 + 0.15 * measure)
        rationale = (f"alinhamento técnico: pontuação {score}" if approve
                     else f"alinhamento técnico insuficiente: pontuação {score}")
        return Vote(self.name, approve, confidence, rationale)


class VolatilityAnalyst:
    name = "analyst_volatility"
    shadow = True

    async def analyze(self, candidate: Candidate, context: dict) -> Vote:
        del candidate
        indicators = context["indicators"]
        if (context["regime"] == "volatile"
                or indicators["atr_14"] / context["close"]
                > limiar_vol_extrema(context.get("granularity_s", 60))):
            return Vote(self.name, False, 0.8, "volatilidade alta: risco de pavio")
        return Vote(self.name, True, 0.5, "volatilidade dentro do normal")


class NewsAnalyst:
    name = "analyst_news"
    shadow = True
    HIGH_IMPACT = ("nfp", "payroll", "cpi", "fomc", "rate decision", "interest rate",
                   "gdp", "inflation", "powell", "ecb", "boc", "boj")

    async def analyze(self, candidate: Candidate, context: dict) -> Vote:
        symbol = context.get("symbol") or candidate.signal.symbol
        if symbol in {"R_100", "R_75", "R_50"}:
            return Vote(self.name, False, 0.0, "external_news_not_applicable")
        summary = context.get("news_summary", "")
        lowered = summary.lower()
        impact = next((word for word in self.HIGH_IMPACT if word in lowered), None)
        if impact:
            return Vote(self.name, False, 0.8, f"notícia de alto impacto: {summary}")
        return Vote(self.name, False, 0.0, "notícias ausentes ou sem vantagem direcional validada")


class EntryTimerAgent:
    name = "entry_timer"
    shadow = True

    async def analyze(self, candidate: Candidate, context: dict) -> Vote:
        indicators = context["indicators"]
        rsi = indicators["rsi_14"]
        adx = indicators["adx_14"]
        if candidate.direction == Direction.CALL:
            approve = (indicators["macd_hist"] > 0 and 50 <= rsi <= 70
                       and context["close"] >= indicators["ema_20"])
        else:
            approve = (indicators["macd_hist"] < 0 and 30 <= rsi <= 50
                       and context["close"] <= indicators["ema_20"])
        if approve:
            return Vote(self.name, True, min(0.9, 0.5 + adx / 100),
                        "fechamento da barra confirmou a entrada")
        return Vote(self.name, False, 0.6, "aguardando o fechamento confirmar")


class ContextScoreAnalyst:
    """Analista sombra que agrega o sentimento das noticias em score de contexto."""
    name = "analyst_context_score"
    shadow = True
    NEGATIVE_TERMS = (
        "crash", "collapse", "bankruptcy", "default", "liquidation",
        "bearish", "downgrade", "recession", "crisis", "panic", "selloff",
        "plunge", "tumble", "slump", "halt", "suspended", "investigation",
        "fraud", "hack", "exploit", "rug", "rugpull", "depeg", "insolvency",
    )

    async def analyze(self, candidate: Candidate, context: dict) -> Vote:
        if context.get("symbol") in {"R_100", "R_75", "R_50"}:
            return Vote(self.name, False, 0.0, "external_market_not_applicable")
        del candidate  # deterministic context only
        market_context = context.get("market_context", {}) or {}
        news_summary = context.get("news_summary", "") or ""
        symbol = context.get("symbol", "")

        # Escolher o sub-dicionário correto do market_context
        mc = self._select_market_context(market_context, symbol)

        score = 0
        sent_pts = 0

        # Sentimento fortemente negativo
        lowered = news_summary.lower()
        if any(term in lowered for term in self.NEGATIVE_TERMS):
            sent_pts = -1
            score += sent_pts
        # news_summary vazio ou sem termos negativos -> 0 (não premia ausência)

        # Decisão de voto
        approve = score >= 1
        if score == 0:
            approve = False

        # Confidence: 0.5 + 0.15 * abs(score), limitado a [0.5, 0.95]
        confidence = 0.5 + 0.15 * abs(score)
        if confidence > 0.95:
            confidence = 0.95

        # Rationale
        if not market_context and not news_summary:
            rationale = "contexto agregado: score 0 (sem dados de contexto)"
        else:
            parts = []
            # Incluir sentimento se market_context tem dados (foi avaliado) ou se news_summary foi fornecido
            if sent_pts != 0 or news_summary or market_context:
                parts.append(f"sentimento={sent_pts:+d}")
            # Se algum dado existe mas não pontuou, ainda incluímos com 0
            if not parts:
                rationale = f"contexto agregado: score {score} (sem regras pontuadas)"
            else:
                rationale = f"contexto agregado: score {score} ({', '.join(parts)})"

        return Vote(self.name, approve, confidence, rationale)

    def _select_market_context(self, market_context: dict, symbol: str) -> dict:
        """Exact asset match only. Missing data cannot borrow another market."""
        value = market_context.get(symbol) if isinstance(market_context, dict) else None
        return value if isinstance(value, dict) else {}


def _validate_indicators(indicators: dict) -> bool:
    """Validate indicators dict has required finite numeric values."""
    required = ("ema_20", "ema_50", "macd_hist", "adx_14", "rsi_14")
    for key in required:
        if key not in indicators:
            return False
        val = indicators[key]
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return False
        if not (float(val) == val and float(val) != float("inf") and float(val) != float("-inf")):
            return False
    rsi = indicators["rsi_14"]
    adx = indicators["adx_14"]
    if not (0 <= rsi <= 100 and 0 <= adx <= 100):
        return False
    return True


def _score_side(direction: Direction, indicators: dict) -> int:
    """Compute technical score for a given direction using the exact formula."""
    score = 0
    if ((direction == Direction.CALL and indicators["ema_20"] > indicators["ema_50"])
            or (direction == Direction.PUT and indicators["ema_20"] < indicators["ema_50"])):
        score += 1
    if ((direction == Direction.CALL and indicators["macd_hist"] > 0)
            or (direction == Direction.PUT and indicators["macd_hist"] < 0)):
        score += 1
    if indicators["adx_14"] >= 20:
        score += 1
    if ((direction == Direction.CALL and indicators["rsi_14"] > 70)
            or (direction == Direction.PUT and indicators["rsi_14"] < 30)):
        score -= 1
    return score


def _confidence_from_score(score: int) -> float:
    """Compute confidence using the exact existing formula."""
    measure = abs(score) if score >= 2 else max(-score, 0)
    return min(0.9, 0.5 + 0.15 * measure)


def forex_technical_direction(candidate: Candidate, context: dict, *, diag=None) -> tuple[Direction, float, str] | None:
    """
    Pure deterministic direction from technical indicators.
    Computes BOTH sides using the exact TechnicalAnalyst formula.
    Returns (direction, confidence, rationale) or None if no eligible side or tie.
    Never mutates candidate. Candidate.direction does not drive the result.
    Kwarg ADITIVO diag (dict opcional): recebe reason_detail e placares
    nos caminhos de None; default None = comportamento legado
    byte-identico (diagnostico, nunca muda o voto).
    """
    def _detail(code, **data):
        if type(diag) is dict:
            diag['reason_detail'] = code
            for k, v in data.items():
                diag[k] = v

    indicators = context.get("indicators")
    if not isinstance(indicators, dict) or not _validate_indicators(indicators):
        _detail('indicators_invalid')
        return None

    call_score = _score_side(Direction.CALL, indicators)
    put_score = _score_side(Direction.PUT, indicators)

    call_eligible = call_score >= 2
    put_eligible = put_score >= 2
    eligible_count = int(call_eligible) + int(put_eligible)

    if eligible_count != 1:
        # v22u (o dono/assistente): inputs validos sem lado dominante =>
        # abstencao registrada (presenca no quorum, sem voto), nunca
        # not_applicable. Invalidos/ausentes seguem indicators_invalid.
        if type(diag) is dict:
            diag['abstain'] = True
        if eligible_count == 2:
            _detail('tie_both_eligible', call_score=call_score, put_score=put_score)
        else:
            _detail('no_eligible_side', call_score=call_score, put_score=put_score)
        return None

    if call_eligible:
        direction = Direction.CALL
        score = call_score
    else:
        direction = Direction.PUT
        score = put_score

    confidence = _confidence_from_score(score)
    rationale = f"score {score}"
    return direction, confidence, rationale


def forex_technical_vote(candidate: Candidate, context: dict | None, *, diag=None) -> dict | None:
    """
    Adapter boundary: converts forex_technical_direction tuple to dict for NumericDirectionalAgent.
    Returns None if context is None or not a dict, or if forex_technical_direction returns None.
    Kwarg ADITIVO diag: encaminhado ao forex_technical_direction; default
    None = comportamento legado byte-identico.
    """
    if not isinstance(context, dict):
        if type(diag) is dict:
            diag['reason_detail'] = 'context_not_dict'
        return None
    result = forex_technical_direction(candidate, context, diag=diag)
    if result is None:
        return None
    direction, confidence, rationale = result
    return {
        "direction": direction.value,
        "confidence": confidence,
        "rationale": rationale,
    }


def forex_volatility_vote(candidate: Candidate, context: dict | None, diag: dict | None = None) -> None:
    """
    Volatility filter only — not applicable for directional vote.
    Validates ATR/regime but NEVER approves CALL or PUT.
    Returns None always. Candidate direction does not drive the result.
    v22t (o dono/assistente): com inputs VALIDOS a ausencia e abstencao
    registrada (diag['abstain']=True -> reason 'abstain' no base.py),
    nunca not_applicable; inputs invalidos/ausentes seguem not_applicable.
    """
    if not isinstance(context, dict):
        return None
    indicators = context.get("indicators")
    if not isinstance(indicators, dict):
        return None
    atr = indicators.get("atr_14")
    close = context.get("close")
    regime = context.get("regime")
    # Validate ATR and close: finite, positive, not bool
    if not isinstance(atr, (int, float)) or isinstance(atr, bool):
        return None
    if not isinstance(close, (int, float)) or isinstance(close, bool):
        return None
    if atr <= 0 or close <= 0:
        return None
    if atr != atr or close != close:  # NaN check
        return None
    if atr == float("inf") or atr == float("-inf") or close == float("inf") or close == float("-inf"):
        return None
    # Validate regime exists
    if regime is None:
        return None
    # v22t: inputs validos — abstencao registrada (presenca no quorum
    # forex, sem voto direcional); o filtro segue SEM direcao.
    if type(diag) is dict:
        diag['abstain'] = True
        diag['reason_detail'] = 'volatility_filter_no_direction'
    # Filter only: never approves CALL or PUT
    return None
