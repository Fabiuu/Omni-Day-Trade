"""Revisao automatica semanal (item 19 rev4): relatorio de domingo com
resultados e SUGESTOES para o dono aprovar. NADA aqui e aplicado: o
modulo so le operacoes e produz o relatorio; toda mudanca exige o OK dele.

Pura, sem IO, fail-closed: op invalida e ignorada, semana sem dados vira
relatorio marcado 'sem_dados'. Sugestoes seguem SOMENTE regras ja
aprovadas:
- parxhora: sugerir aperto so com n>=30 e acerto < breakeven-2pp
  (tighten-only, item 3; NUNCA sugerir afrouxar);
- amostra menor: segmento listado como 'amostra_insuficiente', sem
  sugestao (30 e ruido, regra 20).
"""
from engine.reporting_desempenho import breakeven, liquidadas

SEMANA_S = 7 * 86400
FUSO_BRT_S = -3 * 3600
MIN_SUGESTAO = 30
MARGEM_PP = 0.02


def _op_valida(d):
    return (type(d) is dict and type(d.get('decided_at')) in (int, float)
            and not isinstance(d.get('decided_at'), bool))


def _hora_brt(ts):
    return int(((ts + FUSO_BRT_S) % 86400) // 3600)


def revisar(ops, ref_ts, semana_s=SEMANA_S):
    """Monta a revisao da semana que termina em ref_ts (epoch s).
    Retorna dict com periodo, totais, segmentos e sugestoes (lista,
    possivelmente vazia). Nunca aplica nada."""
    ini = ref_ts - semana_s
    validas = [d for d in ops if _op_valida(d)
               and ini <= d['decided_at'] < ref_ts] if type(ops) is list else []
    liq = liquidadas(validas)
    be = breakeven(liq)
    rel = {'periodo': {'ini': ini, 'fim': ref_ts},
           'ops': len(validas), 'liquidadas': len(liq),
           'wins': sum(1 for d in liq if d.get('result') == 'win'),
           'breakeven': be, 'sugestoes': [], 'segmentos_fracos': [],
           'amostra_insuficiente': []}
    liq_n = rel['liquidadas']
    rel['acerto'] = (rel['wins'] / liq_n) if liq_n else None
    rel['lucro'] = sum(d['profit'] for d in liq
                       if type(d.get('profit')) in (int, float)
                       and not isinstance(d.get('profit'), bool))
    if not liq:
        rel['estado'] = 'sem_dados'
        return rel
    rel['estado'] = 'ok'
    # par x hora: aperto tighten-only, n>=30, acerto < breakeven - 2pp
    grupos = {}
    for d in liq:
        sim = d.get('symbol')
        if type(sim) is str and sim:
            grupos.setdefault((sim, _hora_brt(d['decided_at'])), []).append(d)
    for (sim, hora), g in sorted(grupos.items()):
        n = len(g)
        ac = sum(1 for d in g if d['result'] == 'win') / n
        be_g = breakeven(g)
        if n < MIN_SUGESTAO or be_g is None:
            rel['amostra_insuficiente'].append(
                {'par': sim, 'hora_brt': hora, 'n': n})
            continue
        if ac < be_g - MARGEM_PP:
            rel['segmentos_fracos'].append(
                {'par': sim, 'hora_brt': hora, 'n': n, 'acerto': ac,
                 'breakeven': be_g})
            rel['sugestoes'].append({
                'tipo': 'apertar_par_hora', 'par': sim, 'hora_brt': hora,
                'n': n, 'acerto': ac, 'breakeven': be_g,
                'base': 'item 3: n>=30 e acerto < breakeven-2pp; tighten-only',
                'aplicacao': 'manual: so com OK do dono'})
    return rel
