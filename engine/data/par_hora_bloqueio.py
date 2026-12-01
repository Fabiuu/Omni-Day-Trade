"""Bloqueio par×hora por desempenho (item 3 rev4): bloqueia SOMENTE com
n>=30 liquidadas e acerto < breakeven - 2pp; regra TIGHTEN-ONLY (nunca
afrouxa sozinho: uma vez no estado, o bloqueio so sai por decisao
manual). Regra 20: entra em SOMBRA por padrao - este modulo produz o
REGISTRO da decisao (sugeridos + estado), NUNCA trava compra; a
promocao a DEMO segue o criterio de 100 ops comparaveis +2pp, e no
REAL nada vira oficial sozinho.

Pura, sem IO, fail-closed: op invalida ignorada; grupo sem breakeven
estimavel (so vitorias ou so derrotas e sem payout dado) NUNCA bloqueia
(nao inventa). Hora em BRT (mesmo fuso do painel/revisao semanal).
"""
from engine.reporting_desempenho import breakeven, liquidadas

MIN_OPS = 30
MARGEM_PP = 0.02
FUSO_BRT_S = -3 * 3600


def _hora_brt(ts):
    return int(((ts + FUSO_BRT_S) % 86400) // 3600)


def _chave(par, hora):
    return '%s|%02d' % (par, hora)


def _op_valida(d):
    return (type(d) is dict
            and type(d.get('decided_at')) in (int, float)
            and not isinstance(d.get('decided_at'), bool)
            and type(d.get('symbol')) is str and bool(d.get('symbol')))


def avalia(ops, payout=None):
    """Avalia grupos par×hora. Retorna {'sugeridos': [...], 'avaliados':
    n, 'amostra_insuficiente': [...], 'sem_breakeven': [...]}. Sugerido =
    n>=30 E acerto < breakeven-2pp. Nunca bloqueia fora disso."""
    grupos = {}
    for d in (ops if type(ops) is list else []):
        if _op_valida(d):
            grupos.setdefault((d['symbol'], _hora_brt(d['decided_at'])),
                              []).append(d)
    out = {'sugeridos': [], 'avaliados': 0,
           'amostra_insuficiente': [], 'sem_breakeven': []}
    for (par, hora), g in sorted(grupos.items()):
        liq = liquidadas(g)
        if len(liq) < MIN_OPS:
            out['amostra_insuficiente'].append(
                {'par': par, 'hora_brt': hora, 'n': len(liq)})
            continue
        be = breakeven(liq, payout)
        if be is None:
            out['sem_breakeven'].append(
                {'par': par, 'hora_brt': hora, 'n': len(liq)})
            continue
        out['avaliados'] += 1
        ac = sum(1 for d in liq if d['result'] == 'win') / len(liq)
        if ac < be - MARGEM_PP:
            out['sugeridos'].append(
                {'par': par, 'hora_brt': hora, 'chave': _chave(par, hora),
                 'n': len(liq), 'acerto': ac, 'breakeven': be,
                 'base': 'item 3 rev4: n>=30 e acerto < breakeven-2pp'})
    return out


def fundir(estado_atual, sugeridos, *, agora):
    """TIGHTEN-ONLY: devolve NOVO estado = estado_atual + sugeridos.
    NUNCA remove chave existente (afrouxar so por decisao manual; aqui
    nao ha caminho de remocao). Registro de sombra: cada entrada marca
    sombra=True ate promocao pela regra 20."""
    if type(estado_atual) is not dict or type(agora) not in (int, float):
        raise ValueError('estado/agora invalidos')
    novo = dict(estado_atual)
    for s in (sugeridos if type(sugeridos) is list else []):
        if type(s) is not dict or type(s.get('chave')) is not str:
            continue
        chave = s['chave']
        if chave in novo:
            continue  # ja bloqueado: tighten-only, nada muda
        novo[chave] = {'par': s.get('par'), 'hora_brt': s.get('hora_brt'),
                       'n': s.get('n'), 'acerto': s.get('acerto'),
                       'breakeven': s.get('breakeven'),
                       'bloqueado_em': int(agora), 'sombra': True,
                       'base': s.get('base')}
    return novo


def bloqueado(estado, par, hora_brt):
    """Leitura: a chave esta no estado? (Chamador decide o que faz;
    em sombra, so registra.)"""
    if type(estado) is not dict or type(par) is not str \
            or type(hora_brt) is not int:
        return False
    return _chave(par, hora_brt) in estado
