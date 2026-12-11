"""Relatorio de entradas forcadas (item 1).

O motor entra US$1 a cada 15 min mesmo sem quorum, marcado
quorum=nao. Analise pura, so leitura: le o journal SQLite do motor
(read-only, nunca escreve) e conta/caracteriza as entradas forcadas
a partir das decisoes gravadas (reasons com "quorum=nao" E
"desempate=", a mesma marca do motor).

    python3 -m analysis.entradas_forcadas --journal <journal.db> --saida <dir>

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

Metricas: n de forcadas aprovadas (entradas), proporcao sobre as
decisoes aprovadas, stake (esperado US$1; qualquer outro valor e
listado), intervalo entre forcadas consecutivas (minutos; cadencia
esperada de 15 min), por par, por hora (BRT) e por direcao, e o
resultado liquidado das forcadas que liquidaram (win/loss). Forcada
nao aprovada (approved=0) nao conta como entrada e sai em balde
proprio. Sem amostra nao ha metrica (None, nunca inventa).

Deterministico: mesma entrada => mesma saida (chaves ordenadas, sem
relogio no relatorio).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from analysis import journal_leitura as jl

FUSO_BRT_S = -3 * 3600
CADENCIA_MIN = 15
TOL_CADENCIA_MIN = 1


def _hora_brt(epoch):
    return ((int(epoch) + FUSO_BRT_S) // 3600) % 24


def _mediana(valores):
    if not valores:
        return None
    v = sorted(valores)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def relatorio(decisoes, liquidadas):
    """Relatorio a partir das decisoes e das liquidadas carregadas."""
    aprovadas = [d for d in decisoes if d.get('approved') == 1]
    forcadas = [d for d in aprovadas if jl.eh_entrada_forcada(d.get('reasons'))]
    forcadas_nao_aprovadas = [d for d in decisoes
                              if d.get('approved') != 1
                              and jl.eh_entrada_forcada(d.get('reasons'))]
    liq_por_decisao = {o['decision_id']: o for o in liquidadas}
    # stakes das forcadas
    stakes = []
    for d in forcadas:
        try:
            s = float(d.get('stake'))
            if math.isfinite(s):
                stakes.append(s)
        except (TypeError, ValueError):
            continue
    stakes_diferentes = sorted({s for s in stakes if s != 1.0})
    # intervalos entre forcadas consecutivas (por epoch do sinal)
    epochs = sorted(d['epoch'] for d in forcadas)
    gaps = [(epochs[i + 1] - epochs[i]) / 60.0
            for i in range(len(epochs) - 1)]
    gaps_cadencia = [g for g in gaps
                     if CADENCIA_MIN - TOL_CADENCIA_MIN <= g
                     <= CADENCIA_MIN + TOL_CADENCIA_MIN]
    # recortes
    por_par = {}
    por_hora = {}
    por_direcao = {}
    for d in forcadas:
        por_par.setdefault(d['symbol'], []).append(d)
        por_hora.setdefault('%02d' % _hora_brt(d['epoch']), []).append(d)
        por_direcao.setdefault(d.get('direction'), []).append(d)
    # resultado liquidado das forcadas
    liq_forcadas = [liq_por_decisao[d['decision_id']] for d in forcadas
                    if d['decision_id'] in liq_por_decisao]
    wins = sum(1 for o in liq_forcadas if o['result'] == 'win')
    rel = {
        'item': 1,
        'n_decisoes': len(decisoes),
        'n_aprovadas': len(aprovadas),
        'n_forcadas': len(forcadas),
        'proporcao_forcadas': (len(forcadas) / len(aprovadas)
                               if aprovadas else None),
        'n_forcadas_nao_aprovadas': len(forcadas_nao_aprovadas),
        'stake': {
            'n': len(stakes),
            'todas_1_00': len(stakes_diferentes) == 0,
            'diferentes_de_1_00': stakes_diferentes,
            'media': (sum(stakes) / len(stakes)) if stakes else None,
        },
        'intervalo_min': {
            'n_gaps': len(gaps),
            'mediana': _mediana(gaps),
            'min': min(gaps) if gaps else None,
            'max': max(gaps) if gaps else None,
            'n_cadencia_15min': len(gaps_cadencia),
        },
        'por_par': {k: len(v) for k, v in sorted(por_par.items())},
        'por_hora_brt': {k: len(v) for k, v in sorted(por_hora.items())},
        'por_direcao': {k: len(v) for k, v in sorted(por_direcao.items())
                        if k is not None},
        'liquidado': {
            'n': len(liq_forcadas),
            'wins': wins,
            'losses': len(liq_forcadas) - wins,
            'acerto': (wins / len(liq_forcadas)) if liq_forcadas else None,
        },
    }
    return rel


def _md(rel):
    def fmt(x):
        return 'None' if x is None else ('%.4f' % x if isinstance(x, float)
                                          else str(x))
    linhas = ['# Entradas forcadas (item 1)', '',
               'Fonte: journal SQLite (somente leitura).',
               '| Medida | Valor |', '| --- | --- |',
               '| decisoes | %d |' % rel['n_decisoes'],
               '| aprovadas | %d |' % rel['n_aprovadas'],
               '| forcadas (quorum=nao, aprovadas) | %d |' % rel['n_forcadas'],
               '| proporcao forcadas/aprovadas | %s |'
               % fmt(rel['proporcao_forcadas']),
               '| forcadas nao aprovadas | %d |'
               % rel['n_forcadas_nao_aprovadas'],
               '| stakes diferentes de 1.00 | %s |'
               % (rel['stake']['diferentes_de_1_00'] or 'nenhuma'),
               '| intervalo mediano (min) | %s |'
               % fmt(rel['intervalo_min']['mediana']),
               '| gaps na cadencia de 15 min | %d/%d |'
               % (rel['intervalo_min']['n_cadencia_15min'],
                  rel['intervalo_min']['n_gaps']),
               '| forcadas liquidadas | %d |' % rel['liquidado']['n'],
               '| acerto das forcadas liquidadas | %s |'
               % fmt(rel['liquidado']['acerto']),
               '', '## Por par', '']
    for k, v in rel['por_par'].items():
        linhas.append('- %s: %d' % (k, v))
    linhas += ['', '## Por hora (BRT)', '']
    for k, v in rel['por_hora_brt'].items():
        linhas.append('- %s: %d' % (k, v))
    linhas += ['', '## Por direcao', '']
    for k, v in rel['por_direcao'].items():
        linhas.append('- %s: %d' % (k, v))
    return '\n'.join(linhas) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--journal', required=True, help='journal SQLite')
    ap.add_argument('--saida', required=True, help='diretorio de saida')
    args = ap.parse_args(argv)
    try:
        conn = jl.abre_journal(args.journal)
    except ValueError as e:
        print('erro: %s' % e, file=sys.stderr)
        return 1
    try:
        decisoes = jl.le_decisoes(conn)
        liquidadas = jl.le_decisoes_liquidadas(conn)
    finally:
        conn.close()
    rel = relatorio(decisoes, liquidadas)
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / 'relatorio.json').write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False)
        + '\n', encoding='utf-8')
    (saida / 'relatorio.md').write_text(_md(rel), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
