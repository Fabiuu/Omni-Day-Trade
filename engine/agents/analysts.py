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
        # Inputs validos sem lado dominante = ESPERAR registrado
        # (presenca no quorum, sem voto direcional), nunca
        # not_applicable. Invalidos/ausentes seguem indicators_invalid:
        # abstencao so sem dados, com motivo no diag.
        if type(diag) is dict:
            diag['esperar'] = True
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



def _finito_positivo(v) -> bool:
    return (type(v) in (int, float) and v == v
            and v not in (float("inf"), float("-inf")) and v > 0)


def _finito(v) -> bool:
    return (type(v) in (int, float) and v == v
            and v not in (float("inf"), float("-inf")))


def _esperar(diag, detalhe, rationale, confidence=0.5, **dados):
    """Voto ESPERAR auditavel: dados presentes, sem vantagem direcional.

    O base.py mapeia para registro unavailable/reason_code 'esperar'
    (presenca no quorum, nunca voto direcional nem ordem)."""
    if type(diag) is dict:
        diag['esperar'] = True
        diag['reason_detail'] = detalhe
        diag.update(dados)
    return {"direction": "ESPERAR", "confidence": confidence,
            "rationale": rationale}


def forex_volatility_vote(candidate: Candidate, context: dict | None,
                          diag: dict | None = None) -> dict | None:
    """Voto direcional da volatilidade (frente 1: os 11 votam).

    Com dados validos emite CALL, PUT ou ESPERAR auditavel:
    volatilidade extrema (regime volatile ou ATR/close acima do
    limiar) = ESPERAR (risco de pavio, sem perseguir preco);
    fora isso, a direcao e a do momentum confirmado (EMA20 vs EMA50
    E sinal do MACD concordando); momentum conflitante = ESPERAR.
    Sem dados validos = None (abstencao com motivo no diag).
    Candidate.direction nunca dirige o resultado."""
    del candidate
    if not isinstance(context, dict):
        if type(diag) is dict:
            diag['reason_detail'] = 'context_not_dict'
        return None
    indicators = context.get("indicators")
    if not isinstance(indicators, dict):
        if type(diag) is dict:
            diag['reason_detail'] = 'indicators_missing'
        return None
    atr = indicators.get("atr_14")
    close = context.get("close")
    regime = context.get("regime")
    if not _finito_positivo(atr) or not _finito_positivo(close) \
            or not isinstance(regime, str) or not regime:
        if type(diag) is dict:
            diag['reason_detail'] = 'volatility_inputs_invalid'
        return None
    razao = atr / close
    limiar = limiar_vol_extrema(context.get("granularity_s", 60))
    dados = dict(atr_razao=round(razao, 8), limiar=round(limiar, 8),
                 regime=regime)
    if regime == "volatile" or razao > limiar:
        return _esperar(
            diag, 'volatilidade_extrema',
            f"ESPERAR: volatilidade extrema atr/close={razao:.6f} "
            f"limiar={limiar:.6f} regime={regime}", 0.65, **dados)
    ema20, ema50 = indicators.get("ema_20"), indicators.get("ema_50")
    macd = indicators.get("macd_hist")
    if not (_finito_positivo(ema20) and _finito_positivo(ema50)
            and _finito(macd)):
        if type(diag) is dict:
            diag['reason_detail'] = 'momentum_inputs_invalid'
            diag.update(dados)
        return None
    tendencia = ("CALL" if ema20 > ema50 else
                 "PUT" if ema20 < ema50 else None)
    momentum = "CALL" if macd > 0 else "PUT" if macd < 0 else None
    dados.update(ema20=ema20, ema50=ema50, macd_hist=macd)
    if tendencia is None or momentum is None or tendencia != momentum:
        return _esperar(
            diag, 'momentum_conflitante',
            f"ESPERAR: momentum conflitante ema20={ema20:.6f} "
            f"ema50={ema50:.6f} macd_hist={macd:.6f} "
            f"atr/close={razao:.6f}", 0.5, **dados)
    # Confianca modesta: volatilidade calma (razao longe do limiar)
    # confirma mais; perto do limiar, menos. Nunca passa de 0.65.
    folga = max(0.0, 1.0 - razao / limiar) if limiar > 0 else 0.0
    confidence = round(0.5 + 0.15 * folga, 6)
    if type(diag) is dict:
        diag['reason_detail'] = 'volatilidade_ok_momentum'
        diag.update(dados)
    return {"direction": tendencia, "confidence": confidence,
            "rationale": (f"{tendencia}: volatilidade ok "
                          f"atr/close={razao:.6f} limiar={limiar:.6f} "
                          f"ema20={ema20:.6f} ema50={ema50:.6f} "
                          f"macd_hist={macd:.6f}")}


def forex_entry_timer_vote(candidate: Candidate, context: dict | None,
                           diag: dict | None = None) -> dict | None:
    """Voto direcional do entry_timer (frente 1: os 11 votam).

    Mesma confirmacao de fechamento do EntryTimerAgent, avaliada nos
    DOIS lados: lado confirmado emite CALL/PUT; nenhum lado
    confirmado com dados validos = ESPERAR auditavel; sem dados
    validos = None (abstencao com motivo). Candidate.direction
    nunca dirige o resultado. O guard de calendario (janela de
    alto impacto) segue fora daqui, como gate de entrada."""
    del candidate
    if not isinstance(context, dict):
        if type(diag) is dict:
            diag['reason_detail'] = 'context_not_dict'
        return None
    indicators = context.get("indicators")
    if not isinstance(indicators, dict) or not _validate_indicators(indicators):
        if type(diag) is dict:
            diag['reason_detail'] = 'indicators_invalid'
        return None
    close = context.get("close")
    if not _finito_positivo(close):
        if type(diag) is dict:
            diag['reason_detail'] = 'close_invalid'
        return None
    rsi, adx = indicators["rsi_14"], indicators["adx_14"]
    macd, ema20 = indicators["macd_hist"], indicators["ema_20"]
    confirma_call = macd > 0 and 50 <= rsi <= 70 and close >= ema20
    confirma_put = macd < 0 and 30 <= rsi <= 50 and close <= ema20
    dados = dict(rsi_14=rsi, adx_14=adx, macd_hist=macd,
                 close=close, ema_20=ema20)
    if confirma_call == confirma_put:
        return _esperar(
            diag, 'fechamento_nao_confirmou',
            f"ESPERAR: fechamento nao confirmou entrada "
            f"rsi={rsi:.2f} macd_hist={macd:.6f} close={close:.6f} "
            f"ema20={ema20:.6f}", 0.55, **dados)
    direction = "CALL" if confirma_call else "PUT"
    confidence = round(min(0.9, 0.5 + adx / 100), 6)
    if type(diag) is dict:
        diag['reason_detail'] = 'fechamento_confirmou'
        diag.update(dados)
    return {"direction": direction, "confidence": confidence,
            "rationale": (f"{direction}: fechamento confirmou entrada "
                          f"rsi={rsi:.2f} adx={adx:.2f} "
                          f"macd_hist={macd:.6f} close={close:.6f} "
                          f"ema20={ema20:.6f}")}


def forex_context_vote(candidate: Candidate, context: dict | None,
                       diag: dict | None = None) -> dict | None:
    """Voto direcional do context_score (frente 1: os 11 votam).

    Contexto = regime + tendencia (EMA20 vs EMA50) + forca do USD
    do role_reading do Atlas quando disponivel. Regime volatile ou
    sideways = ESPERAR (contexto sem tendencia operavel); trend com
    USD alinhado confirma o lado; USD contra a tendencia = ESPERAR
    (contexto conflitante). Sem dados validos = None (abstencao
    com motivo). O ajuste de confianca do Atlas segue existindo
    fora daqui; este voto e a leitura direcional do contexto.
    Candidate.direction nunca dirige o resultado."""
    del candidate
    if not isinstance(context, dict):
        if type(diag) is dict:
            diag['reason_detail'] = 'context_not_dict'
        return None
    indicators = context.get("indicators")
    regime = context.get("regime")
    if not isinstance(indicators, dict) or not _validate_indicators(indicators) \
            or not isinstance(regime, str) or not regime:
        if type(diag) is dict:
            diag['reason_detail'] = 'context_inputs_invalid'
        return None
    ema20, ema50, adx = (indicators["ema_20"], indicators["ema_50"],
                         indicators["adx_14"])
    tendencia = ("CALL" if ema20 > ema50 else
                 "PUT" if ema20 < ema50 else None)
    # Forca do USD (Atlas): so quando o role_reading esta disponivel
    # com retorno numerico e o simbolo tem USD numa das pontas.
    usd_lado = None
    usd_return = None
    readings = context.get("role_readings")
    symbol = context.get("symbol")
    if isinstance(readings, dict) and isinstance(symbol, str) \
            and len(symbol) == 9 and symbol.startswith("frx"):
        leitura = readings.get("analyst_context_score")
        if isinstance(leitura, dict) and leitura.get("available") is True:
            bruto = leitura.get("usd_return")
            if _finito(bruto) and bruto != 0:
                usd_return = float(bruto)
                if symbol[3:6] == "USD":
                    usd_lado = "CALL" if usd_return > 0 else "PUT"
                elif symbol[6:9] == "USD":
                    usd_lado = "PUT" if usd_return > 0 else "CALL"
    dados = dict(regime=regime, ema20=ema20, ema50=ema50, adx_14=adx,
                 usd_return=usd_return, usd_lado=usd_lado)
    if regime != "trend" or tendencia is None:
        return _esperar(
            diag, 'contexto_sem_tendencia',
            f"ESPERAR: contexto sem tendencia operavel regime={regime} "
            f"ema20={ema20:.6f} ema50={ema50:.6f} adx={adx:.2f}",
            0.55, **dados)
    if usd_lado is not None and usd_lado != tendencia:
        return _esperar(
            diag, 'contexto_usd_conflitante',
            f"ESPERAR: USD contra a tendencia usd_return={usd_return:.6f} "
            f"lado_usd={usd_lado} tendencia={tendencia} regime={regime}",
            0.55, **dados)
    confidence = round(min(0.75, 0.5 + adx / 200
                           + (0.05 if usd_lado == tendencia else 0.0)), 6)
    if type(diag) is dict:
        diag['reason_detail'] = 'contexto_tendencia'
        diag.update(dados)
    return {"direction": tendencia, "confidence": confidence,
            "rationale": (f"{tendencia}: contexto em tendencia "
                          f"regime={regime} ema20={ema20:.6f} "
                          f"ema50={ema50:.6f} adx={adx:.2f} "
                          f"usd_return={usd_return}")}
