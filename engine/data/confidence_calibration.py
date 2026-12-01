"""update1 3B item 12 (decisão registrada, refinado 14:41): calibracao da
confianca - confianca 0.7 tem de acertar ~70%.

Mapa isotonico (pool adjacent violators) confianca bruta -> taxa de
acerto observada, sobre ops liquidadas (result win/loss) com
confidence numerica. SOMENTE TELEMETRIA neste marco: nada aqui muda
decisao, stake ou gate (regra 20 - sombra primeiro). Amostra minima
100 ops liquidadas: abaixo disso NAO ha mapa (None) e o chamador usa
a confianca bruta ROTULADA "nao calibrada". Funcoes puras,
deterministicas, sem I/O; NUNCA levantam.
"""
from __future__ import annotations

import math

MIN_OPS = 100


def _pontos(ops):
    out = []
    for d in ops:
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
    out.sort(key=lambda t: t[0])
    return out


def mapa_isotonic(ops, *, min_ops=MIN_OPS):
    """Lista de degraus {'conf_ini','conf_fim','taxa','n'} nao
    decrescente em taxa; None quando a amostra e insuficiente."""
    pts = _pontos(ops)
    if len(pts) < min_ops:
        return None
    # blocos: [conf_ini, conf_fim, soma_acertos, n]
    blocos = [[c, c, y, 1] for c, y in pts]
    i = 0
    while i < len(blocos) - 1:
        a, b = blocos[i], blocos[i + 1]
        if a[3] and a[2] / a[3] > b[2] / b[3]:
            a[1] = b[1]
            a[2] += b[2]
            a[3] += b[3]
            del blocos[i + 1]
            i = max(0, i - 1)
        else:
            i += 1
    return [{'conf_ini': b[0], 'conf_fim': b[1],
             'taxa': b[2] / b[3], 'n': b[3]} for b in blocos]


def aplica(mapa, confianca):
    """Confianca calibrada pelo mapa; mapa None = devolve a BRUTA
    (o chamador rotula 'nao calibrada'). Confianca fora de [0,1] ou
    nao numerica = None (nunca inventa)."""
    if (type(confianca) not in (int, float) or isinstance(confianca, bool)
            or not math.isfinite(confianca)
            or not (0.0 <= confianca <= 1.0)):
        return None
    if mapa is None:
        return float(confianca)
    taxa = None
    for degrau in mapa:
        if confianca >= degrau['conf_ini']:
            taxa = degrau['taxa']
        if confianca <= degrau['conf_fim']:
            taxa = degrau['taxa']
            break
    if taxa is None:
        taxa = mapa[-1]['taxa']
    return min(1.0, max(0.0, taxa))
