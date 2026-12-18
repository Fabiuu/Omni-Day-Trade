"""issue 63: replay deterministico de decisoes gravadas rotuladas.

Reexecuta OFFLINE o relatorio de acerto vs breakeven sobre decisoes
ja gravadas e rotuladas (resultado conhecido), sem rede, sem campo e
sem tocar no motor: mesma entrada, em qualquer ordem, gera o mesmo
relatorio (ordenacao canonica, sem relogio).

Entrada (lista de dicts): symbol, direction ('CALL'/'PUT'), epoch,
payout (TOTAL > 1), result ('win'/'loss'/'empate'). Entrada invalida
e ignorada e contada (fail-closed, nunca inventa rotulo). Empate sai
da contagem de n. PnL em stake 1: win = payout-1, loss = -1.

A conta de balde (acerto, breakeven, IC de Wilson) e reusada de
analysis.acerto_breakeven, nunca reimplementada aqui.

    python3 analysis/replay_decisoes.py --journal <db> --saida <dir>

Le o journal em modo somente-leitura (analysis.journal_leitura),
junta decisao + liquidacao por decision_id e escreve relatorio.json
+ relatorio.md. Saida 0 = ok, 1 = erro de dados, 2 = argumentos.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from analysis.acerto_breakeven import cortes, finaliza_balde, novo_balde, \
    soma_op
from analysis.journal_leitura import abre_journal, le_decisoes, \
    le_decisoes_liquidadas

SCHEMA_VERSION = 1


def _valida(decisao):
    """Decisao rotulada normalizada ou None (ignorada, fail-closed)."""
    if type(decisao) is not dict:
        return None
    symbol = decisao.get('symbol')
    direction = decisao.get('direction')
    result = decisao.get('result')
    epoch = decisao.get('epoch')
    payout = decisao.get('payout')
    if type(symbol) is not str or not symbol:
        return None
    if direction not in ('CALL', 'PUT'):
        return None
    if result not in ('win', 'loss', 'empate'):
        return None
    if type(epoch) is not int or epoch <= 0:
        return None
    if type(payout) not in (int, float) or isinstance(payout, bool):
        return None
    payout = float(payout)
    if not math.isfinite(payout) or payout <= 1.0:
        return None
    pnl = payout - 1.0 if result == 'win' else \
        -1.0 if result == 'loss' else 0.0
    return {'symbol': symbol, 'direction': direction, 'epoch': epoch,
            'payout': payout, 'result': result, 'pnl': pnl}


def replay_decisoes(decisoes):
    """Relatorio deterministico do replay (dict, chaves ordenaveis)."""
    validas = []
    ignoradas = 0
    for decisao in decisoes or []:
        norm = _valida(decisao)
        if norm is None:
            ignoradas += 1
        else:
            validas.append(norm)
    # Ordenacao canonica: a ordem de entrada nao muda o relatorio.
    validas.sort(key=lambda d: (d['epoch'], d['symbol'], d['direction'],
                                d['result'], d['payout']))
    rel = cortes(validas)
    por_direcao = {}
    for d in validas:
        balde = por_direcao.setdefault(d['direction'], novo_balde())
        soma_op(balde, {'resultado': d['result'], 'payout': d['payout'],
                        'pnl': d['pnl']})
    rel['schema_version'] = SCHEMA_VERSION
    rel['fonte'] = 'decisoes gravadas rotuladas (replay offline)'
    rel['decisoes'] = len(validas)
    rel['ignoradas'] = rel.get('ignoradas', 0) + ignoradas
    rel['por_direcao'] = {k: finaliza_balde(v)
                          for k, v in sorted(por_direcao.items())}
    rel['sequencia'] = [
        {'epoch': d['epoch'], 'symbol': d['symbol'],
         'direction': d['direction'], 'result': d['result'],
         'payout': d['payout']} for d in validas]
    return rel


def decisoes_rotuladas_do_journal(conn):
    """Decisoes liquidadas do journal com rotulo, direcao e payout.

    Junta le_decisoes + le_decisoes_liquidadas por decision_id (so
    leitura). Decisao sem liquidacao ou liquidacao sem decisao fica
    fora: sem rotulo completo nao entra no replay."""
    decisoes = {d['decision_id']: d for d in le_decisoes(conn)}
    out = []
    for liq in le_decisoes_liquidadas(conn):
        decisao = decisoes.get(liq['decision_id'])
        if decisao is None:
            continue
        out.append({'symbol': decisao['symbol'],
                    'direction': decisao['direction'],
                    'epoch': decisao['epoch'],
                    'payout': decisao['payout'],
                    'result': liq['result']})
    return out


def relatorio_markdown(rel):
    """Versao legivel do replay (deterministica, sem relogio)."""
    def _num(x):
        return '-' if x is None else '%.4f' % x

    def _linha(nome, b):
        return '| %s | %d | %d | %s | %s | %s |' % (
            nome, b['n'], b['wins'], _num(b['acerto']),
            _num(b['breakeven']), b['conclusao'])

    cab = '| corte | n | wins | acerto | breakeven | conclusao |'
    sep = '|---|---:|---:|---:|---:|---|'
    out = ['# Replay de decisoes rotuladas (issue 63)', '',
           'decisoes: %d, ignoradas: %d' % (rel['decisoes'],
                                            rel['ignoradas']), '',
           '## Total', '', cab, sep, _linha('TOTAL', rel['total']), '',
           '## Por direcao', '', cab, sep]
    out += [_linha(k, b) for k, b in rel['por_direcao'].items()]
    out += ['', '## Por par', '', cab, sep]
    out += [_linha(k, b) for k, b in rel['por_par'].items()]
    out += ['', 'Resultado historico, nao e garantia; replay offline, '
            'sem rede e sem ordem.', '']
    return '\n'.join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description='Replay offline de decisoes rotuladas (issue 63).')
    parser.add_argument('--journal', required=True,
                        help='caminho do journal SQLite (somente leitura)')
    parser.add_argument('--saida', default='./replay-decisoes-relatorio',
                        help='diretorio de saida (criado se faltar)')
    args = parser.parse_args(argv)
    try:
        conn = abre_journal(args.journal)
        try:
            decisoes = decisoes_rotuladas_do_journal(conn)
        finally:
            conn.close()
    except ValueError as exc:
        print('replay_decisoes: erro: %s' % exc, file=sys.stderr)
        return 1
    rel = replay_decisoes(decisoes)
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / 'relatorio.json').write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False)
        + '\n', encoding='utf-8')
    (saida / 'relatorio.md').write_text(relatorio_markdown(rel),
                                        encoding='utf-8')
    t = rel['total']
    print('replay_decisoes: %d decisoes (%d wins, acerto %s, '
          'breakeven %s) em %s'
          % (rel['decisoes'], t['wins'],
             ('%.4f' % t['acerto']) if t['acerto'] is not None else '-',
             ('%.4f' % t['breakeven'])
             if t['breakeven'] is not None else '-', saida))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
