"""Payout como peso (item 4 rev4): breakeven = 1/payout + 3pp; fator de
peso limitado a [0.80; 1.25].

Pura, sem IO, fail-closed (ValueError em entrada invalida). NENHUMA
decisao de compra aqui; o chamador aplica o peso.

Convencao: `payout` e o multiplicador de retorno TOTAL da Deriv (stake +
lucro, ex.: 1.94 para 94% liquido) — o mesmo numero do recibo do buy e de
decisions.payout. breakeven = 1/payout (acerto que empata) + 3 pontos
percentuais de margem (rev4). O fator de peso e payout/referencia clampado
em [0.80; 1.25]; a referencia (ex.: payout tipico do par/sinal) vem do
chamador — NUNCA inventada aqui.
"""

FATOR_MIN = 0.80
FATOR_MAX = 1.25
MARGEM_BREAKEVEN_PP = 0.03


def _num(nome, v):
    if type(v) not in (int, float) or isinstance(v, bool):
        raise ValueError('%s invalido' % nome)
    f = float(v)
    if f != f or f in (float('inf'), float('-inf')):
        raise ValueError('%s invalido' % nome)
    return f


def breakeven_payout(payout):
    """1/payout + 3pp. payout deve ser > 1 (retorno total); caso
    contrario ValueError (nunca inventa)."""
    p = _num('payout', payout)
    if p <= 1.0:
        raise ValueError('payout deve ser > 1 (retorno total)')
    return 1.0 / p + MARGEM_BREAKEVEN_PP


def peso_payout(payout, referencia):
    """payout/referencia clampado em [0.80; 1.25]. Ambos > 0;
    referencia > 1 (mesma convencao do payout)."""
    p = _num('payout', payout)
    r = _num('referencia', referencia)
    if p <= 1.0 or r <= 1.0:
        raise ValueError('payout e referencia devem ser > 1 (retorno total)')
    return min(max(p / r, FATOR_MIN), FATOR_MAX)
