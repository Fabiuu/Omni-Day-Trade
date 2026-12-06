"""update1 item 12: estabilidade da calibracao confianca x acerto.

A calibracao isotonica (engine/data/confidence_calibration.py) ja
existe e ja alimenta os tiers no caminho 3B (#138); o medidor
(engine/reporting_desempenho.calibracao) ja mede confianca prevista
x acerto real por faixa. Faltava a ligacao entre os dois: provar que
o mapa e ESTAVEL com amostra suficiente e que os valores calibrados
batem com o acerto medido - e o que o checklist marcava como "nao
provado" no item 12.

Este modulo e a ligacao, em TELEMETRIA (regra 20 - sombra primeiro):
nada aqui muda decisao, stake ou gate. Duas provas:
1. split-half (fora da amostra, o principio de knowledge.py: "Peso
   exige resultados observados fora da amostra"): o mapa da primeira
   metade calibra a segunda metade e vice-versa; os dois mapas tem
   de concordar dentro da tolerancia numa grade fixa de confiancas.
2. medidor: o valor calibrado do mapa (amostra cheia) tem de bater
   com a taxa de acerto observada em cada faixa do medidor.

Amostra minima 100 ops liquidadas (a mesma do mapa): abaixo disso
None (sem veredito; o chamador rotula 'nao calibrada'). Split-half
exige 200 (100 por metade); entre 100 e 199 so o check do medidor
roda e o split-half sai None (nao aplicavel). Funcoes puras,
deterministicas, sem I/O; NUNCA levantam.
"""
from __future__ import annotations

import math

from engine.data.confidence_calibration import aplica, mapa_isotonic

MIN_OPS = 100
MIN_OPS_SPLIT = 200
TOLERANCIA = 0.10
# Mesmas faixas de engine/reporting_desempenho.FAIXAS (o teste trava
# a igualdade; definidas aqui p/ o modulo seguir puro e sem importar
# o reporting).
FAIXAS = ((0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01))
GRADE = (0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95)
MIN_N_FAIXA = 10


def _pontos(ops):
    """(confianca, 1.0 win / 0.0 loss) validos, NA ORDEM DE ENTRADA
    (decided_at) p/ o split-half por tempo. Mesmas regras de
    confidence_calibration._pontos (que ordena por confianca)."""
    out = []
    for d in ops or []:
        if type(d) is not dict:
            continue
        c = d.get('confidence')
        if (type(c) not in (int, float) or isinstance(c, bool)
                or not math.isfinite(c) or not (0.0 <= c <= 1.0)):
            continue
        r = d.get('result')
        if r not in ('win', 'loss'):
            continue
        out.append((float(c), 1.0 if r == 'win' else 0.0))
    return out


def _desvio_grade(mapa_a, mapa_b):
    """Max |aplica(A, c) - aplica(B, c)| na grade fixa; None se um
    dos mapas for None."""
    if mapa_a is None or mapa_b is None:
        return None
    return max(abs(aplica(mapa_a, c) - aplica(mapa_b, c)) for c in GRADE)


def _desvio_medidor(mapa, pts):
    """Max |aplica(mapa, conf_media) - acerto| por faixa do medidor
    com n >= MIN_N_FAIXA; None se nenhuma faixa qualifica."""
    if mapa is None:
        return None
    pior = None
    for lo, hi in FAIXAS:
        g = [(c, y) for c, y in pts if lo <= c < hi]
        if len(g) < MIN_N_FAIXA:
            continue
        media = sum(c for c, _ in g) / len(g)
        acerto = sum(y for _, y in g) / len(g)
        d = abs(aplica(mapa, media) - acerto)
        pior = d if pior is None else max(pior, d)
    return pior


def valida_calibracao(ops, *, min_ops=MIN_OPS, tolerancia=TOLERANCIA):
    """Veredito da estabilidade da calibracao sobre ops liquidadas
    [{'confidence', 'result'}] (mesma populacao do mapa de decisao:
    DEMO executada; o chamador filtra a origem).

    Retorna None sem amostra minima. Senao {'estavel': bool,
    'desvio_split_half': float|None, 'desvio_medidor': float|None,
    'n': int}: 'estavel' True quando o check do medidor passa e o
    split-half passa (ou nao se aplica, n < 200)."""
    try:
        pts = _pontos(ops)
    except Exception:
        return None
    if len(pts) < min_ops:
        return None
    try:
        tol = float(tolerancia)
        if not math.isfinite(tol) or tol < 0.0:
            return None
    except (TypeError, ValueError):
        return None
    mapa = mapa_isotonic(
        [{'confidence': c, 'result': 'win' if y else 'loss'}
         for c, y in pts], min_ops=min_ops)
    if mapa is None:
        return None
    desvio_medidor = _desvio_medidor(mapa, pts)
    desvio_split = None
    if len(pts) >= MIN_OPS_SPLIT:
        meio = len(pts) // 2
        mapa_a = mapa_isotonic(
            [{'confidence': c, 'result': 'win' if y else 'loss'}
             for c, y in pts[:meio]], min_ops=min_ops)
        mapa_b = mapa_isotonic(
            [{'confidence': c, 'result': 'win' if y else 'loss'}
             for c, y in pts[meio:]], min_ops=min_ops)
        desvio_split = _desvio_grade(mapa_a, mapa_b)
    if desvio_medidor is None:
        return {'estavel': False, 'desvio_split_half': desvio_split,
                'desvio_medidor': None, 'n': len(pts)}
    estavel = desvio_medidor <= tol and (
        desvio_split is None or desvio_split <= tol)
    return {'estavel': bool(estavel), 'desvio_split_half': desvio_split,
            'desvio_medidor': desvio_medidor, 'n': len(pts)}
