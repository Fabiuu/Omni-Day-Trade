"""Backtest offline sobre candles M15 locais (item 4).

Le `analysis/dados/<symbol>.json` (baixados por `analysis/candles.py`)
e roda a logica deterministica do motor POR IMPORT, sem copiar a
estrategia — pra nao divergir dela:

    from engine.backtest.backtest_m15 import simula_par, roda, relatorio
    from engine.backtest.payout_map import PAYOUT_PADRAO  # TOTAL 1.75

    python3 analysis/backtest.py --candles <dir> --saida <dir>
        [--pares frxEURUSD,...] [--stake 1.0]

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

Regras (iguais ao backtest do motor, item 6): entrada na abertura do
candle seguinte ao sinal, expiracao de 15 min (fecho desse candle),
payout TOTAL, stake fixo, empate de fecho = devolucao (fora da
contagem). Metricas por par e no total: n trades, wins, losses,
win_rate, profit_total, EV por trade, profit factor, breakeven (do
payout) e comparacao win_rate vs breakeven.

FORA por desenho: agentes LLM, Atlas e TimeMachine — igual ao backtest
do motor. Nunca escreve em agents-memory, nunca alimenta aprendizado,
nunca toca no motor. Resultado historico, NAO e garantia.

Deterministico: mesma entrada => mesma saida (chaves ordenadas, sem
relogio no relatorio).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from analysis import candles as dl
from engine.backtest.backtest_m15 import (AVISO, candles_de_json, relatorio,
                                          roda, simula_par)
from engine.backtest.payout_map import PAYOUT_PADRAO
from engine.backtest.job import PARES_25
from engine.storage.medidor_estatistica import breakeven

SCHEMA_VERSION = 1
STAKE_PADRAO = 1.0


def _metricas(ops, payout):
    """Metricas de uma lista de ops do simula_par (empate fora)."""
    liq = [o for o in ops if o['result'] in ('win', 'loss')]
    empates = sum(1 for o in ops if o['result'] == 'empate')
    wins = sum(1 for o in liq if o['result'] == 'win')
    losses = len(liq) - wins
    ganho = sum(o['pnl'] for o in liq if o['result'] == 'win')
    perda = sum(-o['pnl'] for o in liq if o['result'] == 'loss')
    n = len(liq)
    be = breakeven(payout)
    win_rate = (wins / n) if n else None
    return {'n': n, 'wins': wins, 'losses': losses, 'empates': empates,
            'win_rate': win_rate,
            'profit_total': round(sum(o['pnl'] for o in liq), 6),
            'ev': round(sum(o['pnl'] for o in liq) / n, 6) if n else None,
            'profit_factor': round(ganho / perda, 6) if perda else None,
            'breakeven': be,
            'acima_breakeven': (win_rate > be) if win_rate is not None else None}


def gerar_relatorio(diretorio_candles, pares=None, stake=STAKE_PADRAO,
                    payout=PAYOUT_PADRAO):
    """Roda o backtest offline e devolve o relatorio (dict)."""
    if stake <= 0:
        raise ValueError('stake_invalida')
    diretorio = Path(diretorio_candles)
    if not diretorio.is_dir():
        raise ValueError('diretorio_candles_ausente')
    if pares is None:
        presentes = [p.stem for p in sorted(diretorio.glob('*.json'))]
        pares = [s for s in PARES_25 if s in presentes]
    if not pares:
        raise ValueError('sem_velas')
    desconhecidos = [s for s in pares if s not in PARES_25]
    if desconhecidos:
        raise ValueError('par_desconhecido: %s' % ','.join(desconhecidos))
    candles = {}
    for s in pares:
        rows = dl.carrega_candles(diretorio, s)  # invalido = erro, sem pular
        candles[s] = candles_de_json(s, rows)
    ops_por_par = {}
    for s in pares:
        ops_por_par[s] = simula_par(s, candles[s], payout=payout,
                                    stake=stake)
    # Relatorio padrao do motor (mesma conta, mesma estrutura); o
    # relatorio direto tem que bater com o do roda() — se divergir, e
    # erro, nao relatorio silencioso.
    base = roda(candles, payout=payout, stake=stake)
    if relatorio(ops_por_par)['total'] != base['total']:
        raise ValueError('relatorio_motor_divergente')
    todas = [o for v in ops_por_par.values() for o in v]
    return {'schema_version': SCHEMA_VERSION, 'aviso': AVISO,
            'payout': payout, 'payout_convencao': 'TOTAL', 'stake': stake,
            'pares': {s: _metricas(ops_por_par[s], payout)
                      for s in sorted(ops_por_par)},
            'total': _metricas(todas, payout),
            'pares_sem_dados': sorted(s for s, v in ops_por_par.items()
                                      if not v),
            'motor_total_n': base['total']['n'],
            'motor_total_pnl': base['total']['pnl'],
            'notas': ['entrada na abertura do candle seguinte ao sinal, '
                      'expiracao de 15 min (fecho desse candle).',
                      'payout TOTAL (stake+lucro); empate de fecho = '
                      'devolucao, fora da contagem.',
                      'fora: agentes LLM, Atlas e TimeMachine.',
                      'resultado historico, NAO e garantia; nunca entra '
                      'no aprendizado.']}


def relatorio_markdown(rel):
    """Versao legivel do relatorio (deterministica, sem relogio)."""

    def _pct(x):
        return '-' if x is None else '%.2f' % x

    def _linha(nome, m):
        return ('| %s | %d | %d | %d | %d | %s | %.2f | %s | %s | %s |' % (
            nome, m['n'], m['wins'], m['losses'], m['empates'],
            _pct(m['win_rate']), m['profit_total'], _pct(m['ev']),
            _pct(m['profit_factor']), _pct(m['breakeven'])
            + (' ACIMA' if m['acima_breakeven'] else
               (' abaixo' if m['acima_breakeven'] is False else ''))))

    cab = ('| par | n | wins | losses | empates | win_rate | profit_total '
           '| ev | profit_factor | breakeven |')
    sep = '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|'
    out = ['# Backtest offline M15 (item 4)', '', rel['aviso'], '',
           'payout TOTAL %.2f, stake %.2f' % (rel['payout'], rel['stake']),
           '', '## Total', '', cab, sep, _linha('TOTAL', rel['total']), '',
           '## Por par', '', cab, sep]
    out += [_linha(s, m) for s, m in rel['pares'].items()]
    out += ['', '## Notas', '']
    out += ['- ' + nota for nota in rel['notas']]
    if rel['pares_sem_dados']:
        out.append('- sem dados suficientes: '
                   + ', '.join(rel['pares_sem_dados']))
    out.append('')
    return '\n'.join(out)


def main(argv=None) -> int:
    """CLI: python3 analysis/backtest.py --candles <dir> --saida <dir>.

    Escreve relatorio.json + relatorio.md em --saida. Saida 0 = ok,
    1 = erro de dados, 2 = argumentos invalidos.
    """
    parser = argparse.ArgumentParser(
        description='Backtest offline M15 sobre candles locais (item 4).')
    parser.add_argument('--candles', required=True,
                        help='diretorio com <symbol>.json (analysis/dados/)')
    parser.add_argument('--saida', default='./backtest-relatorio',
                        help='diretorio de saida (criado se faltar)')
    parser.add_argument('--pares', default=None,
                        help='pares separados por virgula (padrao: os 25 '
                             'presentes no diretorio, na ordem do motor)')
    parser.add_argument('--stake', type=float, default=STAKE_PADRAO,
                        help='stake fixa por trade (padrao: 1.0)')
    args = parser.parse_args(argv)
    pares = None
    if args.pares is not None:
        pares = [p.strip() for p in args.pares.split(',') if p.strip()]
        if not pares or any(p not in PARES_25 for p in pares):
            print('backtest: erro: par desconhecido (use PARES_25 do motor)',
                  file=sys.stderr)
            return 2
    if args.stake <= 0:
        print('backtest: erro: --stake precisa ser positiva',
              file=sys.stderr)
        return 2
    try:
        rel = gerar_relatorio(args.candles, pares=pares, stake=args.stake)
    except (ValueError, OSError) as exc:
        print('backtest: erro: %s' % exc, file=sys.stderr)
        return 1
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / 'relatorio.json').write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False) + '\n',
        encoding='utf-8')
    (saida / 'relatorio.md').write_text(relatorio_markdown(rel),
                                        encoding='utf-8')
    t = rel['total']
    print('backtest: %d trades (%d wins, win_rate %s, breakeven %.4f, '
          'profit %.2f) em %s'
          % (t['n'], t['wins'],
             ('%.4f' % t['win_rate']) if t['win_rate'] is not None else '-',
             t['breakeven'], t['profit_total'], saida))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
