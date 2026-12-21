"""Simulação determinística de retornos recentes em modo sombra."""
from __future__ import annotations

import random

from engine.models import Candidate, Direction, Vote


class MonteCarloAgent:
    name = "timemachine"
    shadow = True

    def __init__(self, simulations: int = 2000, seed: int = 19) -> None:
        self.simulations = simulations
        self.seed = seed

    async def analyze(self, candidate: Candidate, context: dict) -> Vote:
        returns = context.get("returns") or []
        if len(returns) < 30:
            return Vote(self.name, False, 0.0, "dados insuficientes para simular")
        steps = max(1, int(context.get("duration_s", 300)) // int(context.get("granularity_s", 60)))
        rng = random.Random(self.seed)
        wins = 0
        for _ in range(self.simulations):
            total = sum(rng.choice(returns) for _ in range(steps))
            if ((candidate.direction == Direction.CALL and total > 0)
                    or (candidate.direction == Direction.PUT and total < 0)):
                wins += 1
        p_win = wins / self.simulations
        breakeven = 1.0 / (1.0 + float(context.get("payout", 0.0)))
        approve = p_win > breakeven + 0.03
        confidence = min(0.9, abs(p_win - breakeven))
        rationale = f"simulação: P(acerto)={p_win:.2f} vs mínimo {breakeven:.2f}"
        return Vote(self.name, approve, confidence, rationale)


import math


def _to_finite_float(value) -> float | None:
    """Convert value to float, returning None on overflow/invalid/non-finite."""
    try:
        f = float(value)
    except (OverflowError, ValueError, TypeError):
        return None
    if not math.isfinite(f):
        return None
    return f


def forex_monte_carlo_vote(candidate: Candidate, context: dict, *, diag=None, margin_extra=0.0) -> dict | None:
    """
    Pure deterministic Monte Carlo direction vote for forex binary options.

    Computes both CALL and PUT probabilities from the SAME sampled total-return draws.
    Never uses candidate.direction. Returns None if exactly one side doesn't pass.
    Kwarg ADITIVO diag (dict opcional): preenchido com reason_detail e
    dados numericos nos caminhos de None; default None = comportamento
    legado byte-identico (diagnostico, nunca muda o voto).
    """
    def _detail(code, **data):
        if type(diag) is dict:
            diag['reason_detail'] = code
            for k, v in data.items():
                diag[k] = v

    # Validate context is a dict
    if not isinstance(context, dict):
        _detail('context_not_dict')
        return None

    # Extract and validate required fields - no defaults, strict validation
    returns = context.get("returns")
    duration_s = context.get("duration_s")
    granularity_s = context.get("granularity_s")
    gross_payout = context.get("gross_payout")

    # Check all required fields present
    if returns is None or duration_s is None or granularity_s is None or gross_payout is None:
        faltando = [k for k, v in (('returns', returns), ('duration_s', duration_s),
                                   ('granularity_s', granularity_s), ('gross_payout', gross_payout))
                    if v is None]
        _detail('missing_field', field=faltando[0] if faltando else 'unknown')
        return None

    # Validate returns: list/tuple, >=30 elements, all finite numeric (not bool, not str)
    if not isinstance(returns, (list, tuple)):
        _detail('returns_not_list')
        return None
    if len(returns) < 30:
        _detail('returns_short', returns_n=len(returns))
        return None
    # Bound for computational safety.
    # v22x36f Azathoth longo (decisão registrada): teto 25000 cobre ~2
    # semanas de M1 (20160); <=10000 legado permanece identico.
    if len(returns) > 25000:
        _detail('returns_too_long', returns_n=len(returns))
        return None

    validated_returns = []
    for r in returns:
        # Reject bool and str (bool is subclass of int in Python)
        if isinstance(r, bool) or isinstance(r, str):
            _detail('returns_invalid_element')
            return None
        # Must be int or float
        if not isinstance(r, (int, float)):
            _detail('returns_invalid_element')
            return None
        f = _to_finite_float(r)
        if f is None:
            _detail('returns_invalid_element')
            return None
        validated_returns.append(f)

    # Validate duration_s: EXACT int 900 (not bool)
    if not isinstance(duration_s, int) or isinstance(duration_s, bool) or duration_s != 900:
        _detail('duration_mismatch')
        return None

    # Validate granularity_s: EXACT int 60 (not bool)
    if not isinstance(granularity_s, int) or isinstance(granularity_s, bool) or granularity_s != 60:
        _detail('granularity_mismatch')
        return None

    # Validate gross_payout: numeric finite > 1 (not bool, not str)
    if isinstance(gross_payout, bool) or isinstance(gross_payout, str):
        _detail('payout_invalid')
        return None
    if not isinstance(gross_payout, (int, float)):
        _detail('payout_invalid')
        return None
    gross_payout_f = _to_finite_float(gross_payout)
    if gross_payout_f is None or gross_payout_f <= 1:
        _detail('payout_invalid')
        return None

    # Compute steps (900 // 60 = 15)
    steps = duration_s // granularity_s
    if steps <= 0:
        _detail('steps_invalid')
        return None
    
    # Run Monte Carlo simulation with fixed seed (existing semantics)
    rng = random.Random(19)
    simulations = 2000
    
    call_wins = 0
    put_wins = 0
    
    for _ in range(simulations):
        total = sum(rng.choice(validated_returns) for _ in range(steps))
        # Fail closed: any non-finite total => None
        if not math.isfinite(total):
            _detail('mc_non_finite')
            return None
        if total > 0:
            call_wins += 1
        elif total < 0:
            put_wins += 1
        # total == 0: neither
    
    p_call = call_wins / simulations
    p_put = put_wins / simulations
    
    # Break-even = 1 / gross_payout, threshold = breakeven + 0.03
    # (+ margin_extra calibrada, presa em [0, 0.05]; default 0.0)
    if (type(margin_extra) not in (int, float)
            or isinstance(margin_extra, bool)
            or not math.isfinite(margin_extra)):
        margin_extra = 0.0
    margin_extra = min(max(float(margin_extra), 0.0), 0.05)
    breakeven = 1.0 / gross_payout_f
    threshold = breakeven + 0.03 + margin_extra
    
    # Check which side(s) pass strict threshold
    call_passes = p_call > threshold
    put_passes = p_put > threshold
    
    # Exactly one side must pass
    if call_passes == put_passes:  # Both True or both False (tie/neither/both)
        # Inputs validos sem lado dominante = ESPERAR registrado
        # (presenca no quorum, sem voto direcional), nunca
        # not_applicable. Invalidos/ausentes seguem reason_detail legado:
        # abstencao so sem dados, com motivo.
        if type(diag) is dict:
            diag['esperar'] = True
        _detail('mc_no_single_side', p_call=round(p_call, 6), p_put=round(p_put, 6),
                threshold=round(threshold, 6))
        return None
    
    if call_passes:
        direction = "CALL"
        pwin = p_call
    else:
        direction = "PUT"
        pwin = p_put
    
    # Confidence: min(0.9, abs(pwin - breakeven)) rounded to 6 decimals
    confidence = round(min(0.9, abs(pwin - breakeven)), 6)
    
    # Rationale: bounded explicit MC numeric only (pwin, breakeven, threshold)
    rationale = f"MC: pwin={pwin:.4f} breakeven={breakeven:.4f} threshold={threshold:.4f}"
    
    return {
        "direction": direction,
        "confidence": confidence,
        "rationale": rationale
    }
