"""Estatistica pura do medidor: intervalo de confianca (Wilson), break-even e
payout observado. Sem I/O, sem estado. Usada pelo medidor por flag (F2) e pelo
relatorio acerto vs break-even (i)."""
from __future__ import annotations

import math
from typing import Optional, Tuple

Z95 = 1.959963984540054


def breakeven(payout: float) -> float:
    """Acerto minimo para empatar numa opcao binaria: 1/(1+payout).
    payout = lucro por unidade apostada quando acerta (ex.: 0.85)."""
    if (not isinstance(payout, (int, float)) or isinstance(payout, bool)
            or not math.isfinite(payout) or payout <= 0):
        raise ValueError('payout_invalido')
    return 1.0 / (1.0 + float(payout))


def wilson(acertos: int, n: int, z: float = Z95) -> Tuple[Optional[float], Optional[float]]:
    """IC de Wilson para a taxa de acerto. n=0 => (None, None): sem amostra
    nao ha intervalo (nunca inventa)."""
    if n < 0 or acertos < 0 or acertos > n:
        raise ValueError('contagem_invalida')
    if n == 0:
        return None, None
    p = acertos / n
    z2 = z * z
    den = 1.0 + z2 / n
    centro = (p + z2 / (2 * n)) / den
    meia = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / den
    return max(0.0, centro - meia), min(1.0, centro + meia)


def payout_observado(lucro: float, ask: float) -> Optional[float]:
    """Payout de uma operacao ganha: lucro / valor apostado (ask_price).
    Perdas e valores invalidos => None (nao ha payout observavel)."""
    try:
        lucro = float(lucro)
        ask = float(ask)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lucro) and math.isfinite(ask)) or ask <= 0 or lucro <= 0:
        return None
    return lucro / ask


def resumo(acertos: int, n: int) -> dict:
    lo, hi = wilson(acertos, n)
    return {'n': n, 'acertos': acertos,
            'taxa': (acertos / n) if n else None,
            'ic_inf': lo, 'ic_sup': hi}
