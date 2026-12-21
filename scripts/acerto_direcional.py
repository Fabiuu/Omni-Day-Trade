"""Medidor de acerto DIRECIONAL dos sinais do painel (SOMENTE LEITURA).

Le run.sqlite (signals + decisions + candles M1) e, opcional, o cycle-log
(contagem de panel_db_no_order e cobertura_janela). Para cada sinal CALL/PUT
do painel em modo sem ordem (decision approved=1, stake 0, reason
panel_db_no_order) compara o fechamento do candle de ENTRADA com o do candle
de EXPIRACAO (DURATION_S = 900 s = 15 min). Empate = nulo (fora de n).

Convencao (PROVADA no codigo): signals.epoch = epoch de FECHAMENTO do ultimo
M1 fechado na borda (_candle_close_epoch). Entrada = close do M1 de abertura
epoch-60. Expiracao = close do M1 de abertura epoch+900-60.

Nunca escreve no banco (sqlite mode=ro), nunca toca ordem/REAL.
"""
import argparse
import json
import math
import sqlite3
import sys
from collections import OrderedDict

DURATION_S = 900
AVISO = ('AVISO: nao prova vantagem. Nao ha payout nem PnL (so taxa de acerto '
         'direcional). Inclui sinais que quote/payout/janela/reserva '
         'barrariam. Amostra pequena nao tem poder estatistico.')


def wilson(acertos, n, z=1.96):
    """Intervalo de Wilson 95%. n=0 -> (None, None)."""
    if n <= 0:
        return (None, None)
    p = acertos / n
    z2 = z * z
    den = 1.0 + z2 / n
    centro = (p + z2 / (2.0 * n)) / den
    meia = z * math.sqrt(p * (1.0 - p) / n + z2 / (4.0 * n * n)) / den
    return (max(0.0, centro - meia), min(1.0, centro + meia))


def _ro(path):
    return sqlite3.connect('file:%s?mode=ro' % str(path).replace('\\', '/'),
                           uri=True, timeout=5)


def carrega_sinais(conn):
    """[(symbol, epoch, direction)] dos sinais do painel sem ordem."""
    q = ('SELECT s.symbol, s.epoch, d.direction FROM decisions d '
         'JOIN signals s ON s.id = d.signal_id '
         "WHERE d.approved = 1 AND d.stake = 0 "
         "AND d.direction IN ('CALL','PUT') "
         "AND d.reasons LIKE '%panel_db_no_order%' "
         'ORDER BY s.epoch, s.symbol')
    vistos = OrderedDict()
    for sym, ep, dire in conn.execute(q):
        vistos[(str(sym), int(ep))] = str(dire)  # 1 por (par, borda)
    return [(k[0], k[1], v) for k, v in vistos.items()]


MOTIVOS_SOMBRA_3B = ('teto_pares_borda', 'perna_repetida',
                     'par_ja_em_operacao', 'direcao_oposta_par',
                     'vol_extrema_sombra', 'sem_quorum_sombra')


def carrega_sombras_3b(conn):
    """{motivo: [(symbol, epoch, direction)]} das decisoes-SOMBRA do 3B
    (regra 20, assistente): o recusado por DECISAO da borda multi
    (teto de 3 pares, perna repetida, par ja em operacao) e medido
    SEPARADO POR MOTIVO - para medir se o teto de 3 deixa dinheiro na
    mesa. reasons '<VERSION>:sombra_3b_<motivo>'; tag desconhecida nao
    entra em motivo nenhum (fail-closed). 1 por (motivo, par, borda)."""
    q = ('SELECT s.symbol, s.epoch, d.direction, d.reasons FROM decisions d '
         'JOIN signals s ON s.id = d.signal_id '
         "WHERE d.approved = 1 AND d.stake = 0 "
         "AND d.direction IN ('CALL','PUT') "
         "AND d.reasons LIKE '%sombra_3b_%' "
         'ORDER BY s.epoch, s.symbol')
    out = OrderedDict()
    for sym, ep, dire, reasons in conn.execute(q):
        motivo = None
        for m in MOTIVOS_SOMBRA_3B:
            if 'sombra_3b_' + m in (reasons or ''):
                motivo = m
                break
        if motivo is None:
            continue
        out.setdefault(motivo, OrderedDict())[(str(sym), int(ep))] = str(dire)
    return {m: [(k[0], k[1], v) for k, v in d.items()]
            for m, d in out.items()}


def relatorio_sombras(conn, duration_s=DURATION_S):
    """Resumo por motivo das sombras de decisao 3B (cada motivo contado
    a parte; mesmo avalia/wilson do painel)."""
    return {m: _resume(avalia(conn, sinais, duration_s))
            for m, sinais in sorted(carrega_sombras_3b(conn).items())}


def _close_m1(conn, symbol, abertura):
    r = conn.execute('SELECT close FROM candles WHERE symbol=? AND '
                     'granularity_s=60 AND epoch=?',
                     (symbol, int(abertura))).fetchone()
    return None if r is None else float(r[0])


def avalia(conn, sinais, duration_s=DURATION_S):
    """Lista de dicts com resultado: acerto/erro/nulo/sem_candle."""
    saida = []
    for sym, ep, dire in sinais:
        entrada = _close_m1(conn, sym, ep - 60)
        saida_p = _close_m1(conn, sym, ep + duration_s - 60)
        if entrada is None or saida_p is None:
            res = 'sem_candle'
        elif saida_p == entrada:
            res = 'nulo'
        elif (saida_p > entrada) == (dire == 'CALL'):
            res = 'acerto'
        else:
            res = 'erro'
        saida.append(dict(symbol=sym, epoch=ep, direction=dire,
                          janela=int(round(ep / float(duration_s))
                                     * duration_s),
                          resultado=res))
    return saida


def _resume(itens):
    ac = sum(1 for i in itens if i['resultado'] == 'acerto')
    er = sum(1 for i in itens if i['resultado'] == 'erro')
    n = ac + er
    lo, hi = wilson(ac, n)
    return dict(sinais=len(itens), n=n, acertos=ac,
                taxa=(round(ac / n, 4) if n else None),
                wilson95=[None if lo is None else round(lo, 4),
                          None if hi is None else round(hi, 4)],
                nulos=sum(1 for i in itens if i['resultado'] == 'nulo'),
                sem_candle=sum(1 for i in itens
                               if i['resultado'] == 'sem_candle'))


def relatorio(itens):
    por_par, por_janela = {}, {}
    for i in itens:
        por_par.setdefault(i['symbol'], []).append(i)
        por_janela.setdefault(i['janela'], []).append(i)
    return dict(total=_resume(itens),
                por_par={k: _resume(v) for k, v in sorted(por_par.items())},
                por_janela={str(k): _resume(v)
                            for k, v in sorted(por_janela.items())},
                aviso=AVISO)


def le_cycle_log(path):
    """Contagem leve: panel_db_no_order e cobertura_janela (cross-check)."""
    pno, cob = 0, []
    erros = 0
    try:
        with open(path, encoding='utf-8') as f:
            for linha in f:
                try:
                    o = json.loads(linha)
                except ValueError:
                    erros += 1
                    continue
                g = o.get('gate_reason')
                if g == 'panel_db_no_order':
                    pno += 1
                elif g == 'cobertura_janela':
                    cob.append(dict(borda=o.get('cob_borda_epoch'),
                                    elegiveis=o.get('cob_elegiveis'),
                                    despachadas=o.get('cob_despachadas')))
    except OSError:
        return None
    return dict(panel_db_no_order=pno, janelas_cobertura=len(cob),
                linhas_invalidas=erros)


def formata(rel, extra=None):
    t = rel['total']
    L = ['Acerto direcional (painel sem ordem), expiracao %d min'
         % (DURATION_S // 60),
         'TOTAL: sinais=%d n=%d acertos=%d taxa=%s IC95(Wilson)=%s nulos=%d '
         'sem_candle=%d' % (t['sinais'], t['n'], t['acertos'], t['taxa'],
                            t['wilson95'], t['nulos'], t['sem_candle'])]
    for k, v in rel['por_par'].items():
        L.append('  par %s: n=%d acertos=%d taxa=%s IC95=%s' % (
            k, v['n'], v['acertos'], v['taxa'], v['wilson95']))
    for k, v in rel['por_janela'].items():
        L.append('  janela %s: n=%d acertos=%d taxa=%s sinais=%d' % (
            k, v['n'], v['acertos'], v['taxa'], v['sinais']))
    if extra:
        L.append('cycle-log: %s' % json.dumps(extra, sort_keys=True))
    L.append(rel['aviso'])
    return '\n'.join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--db', required=True, help='run.sqlite (so leitura)')
    ap.add_argument('--cycle-log', default='')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    conn = _ro(a.db)
    try:
        itens = avalia(conn, carrega_sinais(conn))
    finally:
        conn.close()
    rel = relatorio(itens)
    extra = le_cycle_log(a.cycle_log) if a.cycle_log else None
    conn = _ro(a.db)
    try:
        sombras = relatorio_sombras(conn)
    finally:
        conn.close()
    rel['por_motivo_sombra_3b'] = sombras
    if a.json:
        rel['cycle_log'] = extra
        print(json.dumps(rel, sort_keys=True))
    else:
        print(formata(rel, extra))
        for m, v in sombras.items():
            print('  sombra %s: sinais=%d n=%d acertos=%d taxa=%s IC95=%s'
                  % (m, v['sinais'], v['n'], v['acertos'], v['taxa'],
                     v['wilson95']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
