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


def confianca_exigida(payout, *, piso):
    """Confianca minima exigida = breakeven do payout TOTAL (1/payout),
    do helper UNICO engine.storage.medidor_estatistica.breakeven (ponto
    unico de normalizacao, decisao registrada). Item 6: liga o payout a
    confianca exigida SEM mexer nos tiers vigentes - quem aplica e o
    chamador (sem wiring nesta fase).

    payout ausente (None) ou invalido (taxa < 1, NaN, tipo errado):
    fallback = breakeven do PISO (forex_min_payout_total, 1.75 - o MAIS
    exigente, mesma decisao do raiden_guard_vol), logado; NUNCA 0 e
    NUNCA a media. piso vem do chamador e e validado (fail-closed:
    piso invalido = ValueError)."""
    import logging
    from engine.storage.medidor_estatistica import (
        breakeven as _breakeven_total, payout_total as _payout_total)
    p = _num('piso', piso)
    if p <= 1.0:
        raise ValueError('piso deve ser > 1 (retorno total)')
    origem = None
    if payout is None:
        origem = 'sem_payout_real'
    else:
        try:
            payout = _payout_total(payout)
        except (TypeError, ValueError):
            origem = 'payout_invalido'
    if origem is not None:
        logging.getLogger('odt.cadeia').warning(
            'confianca_exigida payout_fallback origem=%s piso=%.2f',
            origem, p)
        payout = p
    return _breakeven_total(payout)


FLAG_ITEM6 = 'ODT_ITEM6_PAYOUT_CONF'
_VALORES_ON_ITEM6 = ('1', 'true', 'yes', 'on')
_VALORES_OFF_ITEM6 = ('0', 'false', 'no', 'off')


def le_flag_item6(env=None):
    """Le a flag do gate payout->confianca exigida (item 6, aprovacao do
    dono). Ligada por padrao (gate tighten-only, so na DEMO).

    '1'/'true'/'yes'/'on' liga; '0'/'false'/'no'/'off' desliga
    (case-insensitive). Valor invalido: recusa o valor e cai no default
    ligado, devolvendo (True, erro) para o chamador logar o erro de forma
    clara - a leitura da flag NUNCA derruba o ciclo (mesmo padrao da
    flag da medicao item 11).
    """
    import os
    environ = os.environ if env is None else env
    bruto = environ.get(FLAG_ITEM6)
    if bruto is None:
        return True, None
    valor = str(bruto).strip().lower()
    if valor in _VALORES_ON_ITEM6:
        return True, None
    if valor in _VALORES_OFF_ITEM6:
        return False, None
    return True, 'flag_invalida_%s=%r' % (FLAG_ITEM6, bruto)
