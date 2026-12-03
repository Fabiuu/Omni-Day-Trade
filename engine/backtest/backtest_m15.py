"""Backtest M15 somente leitura (item 6, decisão registrada).

Simula a operacao real sobre candles M15 fechados da Deriv (~52 dias):
entrada na ABERTURA da borda (candle seguinte ao sinal), expiracao de
15 min (fecho desse candle), payout por par e stake fixo. Sinais so
DETERMINISTICOS: numerico (RSI, Bollinger, +DI/-DI, padrao de candle,
do estudo de base) e, opcional e pesado, o estudo de grafico. A regra do
fallback forcado a cada 15 min: sem maioria entre os sinais, desempata
por +DI/-DI e, se zero, pela direcao do ultimo candle (proxy do p_call
do TimeMachine, que depende de Monte Carlo e fica fora).

FORA por desenho (escrito no relatorio): agentes LLM (custo e 429),
Atlas (precisa dos feeds USD historicos, que o cache M15 nao tem) e
TimeMachine. Nao toca motor, perfil nem memoria; NUNCA grava em
agents-memory nem alimenta aprendizado. Empate de fecho = devolucao
(fora da contagem). P&L: vitoria +stake*(payout_total-1) via helper
lucro_vitoria, derrota -stake. payout = TOTAL (stake+lucro).
"""
from __future__ import annotations

import json
from pathlib import Path

from engine.models import Candle
from engine.storage.medidor_estatistica import breakeven, lucro_vitoria

DURACAO_S = 900
# Fonte unica (ordem registrada 03/12): o padrao mora em payout_map.
from engine.backtest.payout_map import PAYOUT_PADRAO  # noqa: F401
STAKE_PADRAO = 1.0
FUSO_BRT_S = -3 * 3600
AVISO = ('Backtest de sinais deterministicos sobre M15 em cache. Fora: '
         'agentes LLM, Atlas e TimeMachine. Resultado historico, NAO e '
         'garantia e NUNCA entra no aprendizado.')


def candles_de_json(symbol, rows):
    """Lista de [epoch, o, h, l, c] ou dicts -> Candle M15 ordenados;
    linhas invalidas sao descartadas."""
    out = []
    for r in rows if type(rows) is list else []:
        try:
            if type(r) is dict:
                v = (r['epoch'], r['open'], r['high'], r['low'], r['close'])
            else:
                v = tuple(r[:5])
            out.append(Candle(symbol=symbol, granularity_s=DURACAO_S,
                              epoch=int(v[0]), open=float(v[1]),
                              high=float(v[2]), low=float(v[3]),
                              close=float(v[4])))
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    out.sort(key=lambda c: c.epoch)
    return out


def carrega_dir(directory):
    """{symbol: [Candle]} de <directory>/<symbol>.json (cache de velas)."""
    res = {}
    for p in sorted(Path(directory).glob('*.json')):
        try:
            if p.is_symlink() or p.stat().st_size > 8_000_000:
                continue
            res[p.stem] = candles_de_json(
                p.stem, json.loads(p.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue
    return res


def _sgn(x):
    return 1 if x > 0 else (-1 if x < 0 else 0)


def lado_do_sinal(sig, candle, usar_grafico=None):
    """(lado, motivo) do sinal numerico de um candle fechado. Soma dos
    sinais direcionais; sem maioria = regra de desempate (fallback)."""
    votos = [sig.get(k, 0) for k in ('rsi_extreme', 'bollinger_touch',
                                     'plus_di_cross', 'candle_pattern')]
    if usar_grafico:
        votos += [usar_grafico.get(k, 0) for k in (
            'stoch_extreme', 'pivot_sr', 'fibonacci_zone', 'mtf_trend')]
    s = sum(votos)
    if s != 0:
        return ('CALL' if s > 0 else 'PUT'), 'maioria'
    d = _sgn(sig.get('plus_di_cross', 0))
    if d != 0:
        return ('CALL' if d > 0 else 'PUT'), 'desempate_di'
    return ('CALL' if candle.close >= candle.open else 'PUT'), 'desempate_candle'


def simula_par(symbol, candles, *, payout=PAYOUT_PADRAO,
               stake=STAKE_PADRAO, grafico_ultimas=0, min_velas=200):
    """Lista de operacoes simuladas de um par. Sem velas suficientes = []."""
    from engine.data.base_study import _sinais_frame
    if len(candles) < min_velas:
        return []
    ordered, sinais = _sinais_frame(candles)
    ops = []
    inicio_g = len(ordered) - int(grafico_ultimas) if grafico_ultimas else None
    for i in range(len(ordered) - 1):
        sig = sinais[i]
        if sig is None:
            continue
        nxt = ordered[i + 1]
        if nxt.epoch - ordered[i].epoch != DURACAO_S:
            continue  # buraco no cache: sem borda valida
        g = None
        if inicio_g is not None and i >= inicio_g and i >= 299:
            try:
                from engine.signals.chart_study import compute_chart_study
                g = compute_chart_study(ordered[max(0, i - 299):i + 1])
            except Exception:
                g = None
        lado, motivo = lado_do_sinal(sig, ordered[i], g)
        if nxt.close == nxt.open:
            res = 'empate'
        else:
            res = 'win' if (nxt.close > nxt.open) == (lado == 'CALL') \
                else 'loss'
        pnl = (lucro_vitoria(stake, payout) if res == 'win'
               else (-stake if res == 'loss' else 0.0))
        ops.append({'symbol': symbol, 'direction': lado, 'epoch': nxt.epoch,
                    'hora_brt': int(((nxt.epoch + FUSO_BRT_S) % 86400)
                                    // 3600),
                    'result': res, 'pnl': pnl, 'payout': payout,
                    'motivo': motivo})
    return ops


def _agrega(ops):
    liq = [o for o in ops if o['result'] in ('win', 'loss')]
    n = len(liq)
    if not n:
        return {'n': 0, 'acerto': None, 'breakeven': None, 'pnl': 0.0,
                'acima': None}
    w = sum(1 for o in liq if o['result'] == 'win')
    pay = sum(o['payout'] for o in liq) / n
    be = breakeven(pay)
    return {'n': n, 'acerto': w / n, 'breakeven': be,
            'pnl': sum(o['pnl'] for o in liq), 'acima': (w / n) > be}


def relatorio(ops_por_par):
    """{'total','par','hora','direcao','pares_sem_dados','aviso'}."""
    todas = [o for v in ops_por_par.values() for o in v]
    out = {'total': _agrega(todas), 'aviso': AVISO,
           'pares_sem_dados': sorted(k for k, v in ops_por_par.items()
                                     if not v)}
    for nome, chave in (('par', lambda o: o['symbol']),
                        ('hora', lambda o: o['hora_brt']),
                        ('direcao', lambda o: o['direction'])):
        g = {}
        for o in todas:
            g.setdefault(chave(o), []).append(o)
        out[nome] = {k: _agrega(g[k]) for k in sorted(g, key=str)}
    return out


def _pct(x):
    return '-' if x is None else '%.1f%%' % (100.0 * x)


def texto(r):
    L = ['=== BACKTEST M15 (somente leitura) ===', r['aviso']]
    t = r['total']
    L.append('TOTAL: N=%d acerto=%s break-even=%s P&L=%.2f' % (
        t['n'], _pct(t['acerto']), _pct(t['breakeven']), t['pnl']))
    for nome in ('par', 'hora', 'direcao'):
        L.append('Por %s:' % nome)
        for k, v in r[nome].items():
            L.append('  %s: N=%d acerto=%s break-even=%s P&L=%.2f%s' % (
                k, v['n'], _pct(v['acerto']), _pct(v['breakeven']),
                v['pnl'], '' if v['acima'] is None
                else (' ACIMA' if v['acima'] else ' abaixo')))
    if r.get('payout_padrao'):
        L.append('AVISO: payout padrao %.2f (ultimo recurso, sem payout do '
                 'seletor nem registrado) em: %s' % (
                     r.get('payout_padrao_valor', PAYOUT_PADRAO),
                     ', '.join(r['payout_padrao'])))
    L.append('Grafico: %s' % ('LIGADO (ultimas barras)' if r.get('grafico')
                              else 'desligado'))
    if r['pares_sem_dados']:
        L.append('Sem dados suficientes: ' + ', '.join(r['pares_sem_dados']))
    return '\n'.join(L)


def roda(candles_por_par, *, payouts=None, payout=PAYOUT_PADRAO,
         stake=STAKE_PADRAO, grafico_ultimas=0, fontes=None,
         progresso=None):
    payouts = payouts if type(payouts) is dict else {}
    res = {}
    padrao = []
    syms = sorted(candles_por_par)
    for k, sym in enumerate(syms):
        if callable(progresso):
            progresso(k, len(syms), sym)
        p = payouts.get(sym)
        if type(p) in (int, float) and p > 0:
            p = float(p)
            if (fontes or {}).get(sym) == 'padrao':
                padrao.append(sym)
        else:
            p = payout
            padrao.append(sym)
        res[sym] = simula_par(sym, candles_por_par[sym], payout=p,
                              stake=stake, grafico_ultimas=grafico_ultimas)
    r = relatorio(res)
    r['payout_padrao'] = sorted(set(padrao))
    r['payout_padrao_valor'] = payout
    r['grafico'] = bool(grafico_ultimas)
    if callable(progresso):
        progresso(len(syms), len(syms), None)
    return r
