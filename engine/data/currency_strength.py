"""Forca por moeda (v22x36f item 7, decisão registrada): Atlas deixa de ser so
dolar caseiro e passa a medir a forca de CADA moeda a partir dos pares
frx disponiveis (ate os 25 do universo).

strength(ccy) = media dos log-retornos assinados dos pares validos que
contem a moeda (+ret quando a moeda e a base, -ret quando e o quote).
Mesma disciplina do usd_proxy: epochs consistentes, precos finitos
positivos, sem extrapolar; grupo com MENOS de MIN_PARES pares no mesmo
epoch = None (sem dado, nunca inventado). Contexto para o ajuste de
confianca, NUNCA voto proprio, NUNCA gate.
"""
from __future__ import annotations

import math
from typing import Any

MIN_PARES = 4


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _entries(snapshot):
    """{pair: (epoch, close)} validas de um snapshot; invalido pulado."""
    out = {}
    if not isinstance(snapshot, dict):
        return out
    for pair, entry in snapshot.items():
        if (type(pair) is not str or len(pair) != 9
                or not pair.startswith('frx') or not isinstance(entry, dict)):
            continue
        epoch, close = entry.get('epoch'), entry.get('close')
        if not _finite(epoch) or not _finite(close) or close <= 0:
            continue
        out[pair] = (epoch, float(close))
    return out


def currency_strength_context(previous: dict, current: dict) -> dict | None:
    """{'available': True, 'as_of_epoch', 'previous_epoch',
    'strengths': {ccy: float}, 'pairs': int} ou None.

    Usa o maior grupo de pares presentes nos DOIS snapshots com o
    mesmo (prev_epoch, curr_epoch) e curr_epoch > prev_epoch."""
    prev = _entries(previous)
    curr = _entries(current)
    comuns = set(prev) & set(curr)
    if len(comuns) < MIN_PARES:
        return None
    grupos = {}
    for pair in comuns:
        chave = (prev[pair][0], curr[pair][0])
        if chave[1] <= chave[0]:
            continue
        grupos.setdefault(chave, []).append(pair)
    if not grupos:
        return None
    (prev_epoch, curr_epoch), pares = max(grupos.items(),
                                          key=lambda kv: len(kv[1]))
    if len(pares) < MIN_PARES:
        return None
    soma = {}
    conta = {}
    for pair in pares:
        ret = math.log(curr[pair][1]) - math.log(prev[pair][1])
        if not math.isfinite(ret):
            continue
        base, quote = pair[3:6], pair[6:9]
        soma[base] = soma.get(base, 0.0) + ret
        soma[quote] = soma.get(quote, 0.0) - ret
        conta[base] = conta.get(base, 0) + 1
        conta[quote] = conta.get(quote, 0) + 1
    if not conta:
        return None
    strengths = {ccy: soma[ccy] / conta[ccy] for ccy in conta}
    return {'available': True, 'as_of_epoch': curr_epoch,
            'previous_epoch': prev_epoch, 'strengths': strengths,
            'pairs': len(pares)}
