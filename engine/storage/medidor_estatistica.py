"""Estatistica pura do medidor: intervalo de confianca (Wilson), break-even e
conversoes de payout. Sem I/O, sem estado. Usada pelo medidor por flag (F2) e
pelo relatorio acerto vs break-even (i).

CONVENCAO UNICA DE PAYOUT (confirmada no banco real, decisions.payout):
payout_total = retorno bruto por unidade apostada (stake + lucro; ex.: 1.82
para stake 1). payout_taxa = so o lucro por unidade (ex.: 0.82).
decisions.payout e payout_total. As conversoes e o break-even passam por ESTE
modulo; nenhum outro lugar converte.
"""
from __future__ import annotations

import math
from typing import Optional, Tuple

Z95 = 1.959963984540054


def payout_total(x) -> float:
    """Valida payout TOTAL (stake + lucro por unidade; ex.: 1.82).
    Tem de ser > 1: valor <= 1 e invalido ou taxa contaminada."""
    if (not isinstance(x, (int, float)) or isinstance(x, bool)
            or not math.isfinite(x) or x <= 1):
        raise ValueError('payout_total_invalido')
    return float(x)


def payout_taxa(x) -> float:
    """Valida payout TAXA (so lucro por unidade; ex.: 0.82). Tem de ser > 0."""
    if (not isinstance(x, (int, float)) or isinstance(x, bool)
            or not math.isfinite(x) or x <= 0):
        raise ValueError('payout_taxa_invalido')
    return float(x)


def taxa_de_total(total: float) -> float:
    """taxa = total - 1 (1.82 -> 0.82)."""
    return payout_total(total) - 1.0


def total_de_taxa(taxa: float) -> float:
    """total = 1 + taxa (0.82 -> 1.82)."""
    return 1.0 + payout_taxa(taxa)


def lucro_vitoria(stake: float, total: float) -> float:
    # Lucro de uma vitoria: stake * (total - 1) = stake * taxa. Ponto
    # UNICO de P&L com payout - nenhum outro lugar calcula stake*payout.
    # (regra do dono 2026-12-02 12:49)
    if (not isinstance(stake, (int, float)) or isinstance(stake, bool)
            or not math.isfinite(stake) or stake < 0):
        raise ValueError('stake_invalido')
    return float(stake) * taxa_de_total(total)


def breakeven(total: float) -> float:
    """Acerto minimo para empatar numa opcao binaria: stake/payout_total =
    1/total (ex.: 1/1.82 ~= 54.9%). Ponto UNICO de normalizacao."""
    return 1.0 / payout_total(total)


def breakeven_da_taxa(taxa: float) -> float:
    """Mesmo break-even a partir da taxa: 1/(1+taxa). Converte e delega."""
    return breakeven(total_de_taxa(taxa))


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


def taxa_observada(lucro: float, ask: float) -> Optional[float]:
    """Taxa observada de uma operacao ganha: lucro / valor apostado (ask).
    Perdas e valores invalidos => None (nao ha payout observavel).
    Total observado = total_de_taxa(taxa_observada(...))."""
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
