"""Relatorio de payout cotado vs usado (item 11).

Mede o payout cotado (payout_sinal, disponivel) contra o payout que
a decisao de fato usou, e os eventos de divergencia, a partir do
journal SQLite do motor (somente leitura, nunca escreve). A medicao
e a do motor (engine/storage/payout_sinal_medicao.mede_payout_sinal,
convencao TOTAL nas duas pontas; divergente quando
|disponivel - usado| > 0.05).

    python3 -m analysis.payout_sinal --journal <journal.db> --saida <dir>

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

Metricas: n de medicoes payout_sinal, n de divergentes, taxa de
divergencia, divergencia media e maxima, por par; e, como contexto,
a distribuicao do payout usado (decisions.payout) por par. Sem
medicao payout_sinal no journal, n=0 e motivo='sem_medicao' (nunca
inventa comparacao).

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
from engine.storage.payout_sinal_medicao import TOLERANCIA_DIVERGENCIA_PAYOUT


def _media(valores):
    return (sum(valores) / len(valores)) if valores else None


def relatorio(medicoes, decisoes):
    """Relatorio a partir das medicoes payout_sinal e das decisoes."""
    divs = [m['divergencia'] for m in medicoes]
    n_div = sum(1 for m in medicoes if m['divergente'])
    por_par = {}
    for m in medicoes:
        por_par.setdefault(m.get('symbol') or 'sem_par', []).append(m)
    por_par_rel = {}
    for par in sorted(por_par):
        g = por_par[par]
        nd = sum(1 for m in g if m['divergente'])
        por_par_rel[par] = {
            'n': len(g), 'divergentes': nd,
            'taxa_divergencia': (nd / len(g)) if g else None,
            'divergencia_media': _media([m['divergencia'] for m in g]),
            'divergencia_max': max((m['divergencia'] for m in g),
                                   default=None),
        }
    # contexto: payout usado (decisions.payout, convencao TOTAL)
    usados = []
    usado_por_par = {}
    for d in decisoes:
        try:
            p = float(d.get('payout'))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(p) or p <= 1.0:
            continue
        usados.append(p)
        usado_por_par.setdefault(d['symbol'], []).append(p)
    rel = {
        'item': 11,
        'tolerancia_divergencia': TOLERANCIA_DIVERGENCIA_PAYOUT,
        'n_medicoes': len(medicoes),
        'motivo': (None if medicoes else 'sem_medicao_payout_sinal'),
        'n_divergentes': n_div,
        'taxa_divergencia': (n_div / len(medicoes)) if medicoes else None,
        'divergencia_media': _media(divs),
        'divergencia_max': max(divs) if divs else None,
        'por_par': por_par_rel,
        'payout_usado': {
            'n': len(usados),
            'media': _media(usados),
            'min': min(usados) if usados else None,
            'max': max(usados) if usados else None,
            'por_par': {k: {'n': len(v), 'media': _media(v)}
                        for k, v in sorted(usado_por_par.items())},
        },
    }
    return rel


def _md(rel):
    def fmt(x):
        return 'None' if x is None else ('%.4f' % x if isinstance(x, float)
                                          else str(x))
    linhas = ['# Payout cotado vs usado (item 11)', '',
               'Fonte: journal SQLite (somente leitura).',
               'Tolerancia de divergencia: %s (convencao TOTAL).'
               % fmt(rel['tolerancia_divergencia']),
               '| Medida | Valor |', '| --- | --- |',
               '| medicoes payout_sinal | %d |' % rel['n_medicoes'],
               '| divergentes | %d |' % rel['n_divergentes'],
               '| taxa de divergencia | %s |' % fmt(rel['taxa_divergencia']),
               '| divergencia media | %s |' % fmt(rel['divergencia_media']),
               '| divergencia maxima | %s |' % fmt(rel['divergencia_max']),
               '| payout usado (n) | %d |' % rel['payout_usado']['n'],
               '| payout usado medio | %s |'
               % fmt(rel['payout_usado']['media']),
               '', '## Por par', '']
    for par in sorted(rel['por_par']):
        g = rel['por_par'][par]
        linhas.append('- %s: n=%d, divergentes=%d, taxa=%s, div_media=%s, '
                     'div_max=%s' % (par, g['n'], g['divergentes'],
                                     fmt(g['taxa_divergencia']),
                                     fmt(g['divergencia_media']),
                                     fmt(g['divergencia_max'])))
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
        medicoes = jl.le_payout_sinal(conn)
        decisoes = jl.le_decisoes(conn)
    finally:
        conn.close()
    rel = relatorio(medicoes, decisoes)
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / 'relatorio.json').write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False)
        + '\n', encoding='utf-8')
    (saida / 'relatorio.md').write_text(_md(rel), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
