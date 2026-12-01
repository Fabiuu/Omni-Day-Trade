#!/usr/bin/env python3
"""Analise das reconexoes do feed (decisão registrada / 13:32:48).

Reconexoes a cada 5-6 min com feed fresco merecem explicacao. Este
script le o jsonl do --feed-tick-log (FEED_TICK / FEED_RESUBSCRIBE /
FEED_RECONNECT) e, quando dado, o JSON final do feed_diag (trilha de
reconnect_attempts com error_class/fase, close_code capturado ANTES do
cleanup no f9y, episode_resets do f9x, gaps de tick do v22m2f6) e emite
UM resumo JSON em stdout:

- total e cadencia dos resubscribes (por simbolo; intervalos min/p50/max)
- classes de erro e fases das tentativas (o POR QUE da reconexao)
- close_code / close_reason / socket state, quando presentes no diag
- episode_resets (resets proativos) e gaps de tick por conexao

Somente leitura, stdlib puro, nunca loga str(exc) de provedor.
Saida: rc0 ok | rc2 config_invalid | rc4 dados_invalidos.
"""
import argparse
import json
import sys


def _p50(valores):
    if not valores:
        return None
    vs = sorted(valores)
    k = (len(vs) - 1) * 0.5
    lo = int(k)
    hi = min(lo + 1, len(vs) - 1)
    return vs[lo] + (vs[hi] - vs[lo]) * (k - lo)


def _emit(status, rc, **kw):
    print(json.dumps(dict(status=status, **kw), allow_nan=False,
                     sort_keys=True))
    return rc


def _le_feed_log(path):
    """Devolve (resubs, reconnects, ticks_por_symbol) ou None."""
    resubs = []
    reconnects = []
    ticks = {}
    try:
        with open(path, encoding='utf-8') as fh:
            for linha in fh:
                try:
                    ev = json.loads(linha)
                except (ValueError, TypeError):
                    continue
                if type(ev) is not dict:
                    continue
                tipo = ev.get('type')
                if tipo == 'FEED_RESUBSCRIBE':
                    resubs.append(ev)
                elif tipo == 'FEED_RECONNECT':
                    reconnects.append(ev)
                elif tipo == 'FEED_TICK':
                    s = ev.get('symbol') or '?'
                    ticks[s] = ticks.get(s, 0) + 1
    except OSError:
        return None
    return resubs, reconnects, ticks


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--feed-log', required=True)
    ap.add_argument('--feed-diag', default=None)
    args = ap.parse_args(argv)
    if args.feed_log is not None and type(args.feed_log) is not str:
        return _emit('config_invalid', 2, fields=['feed_log'])

    lido = _le_feed_log(args.feed_log)
    if lido is None:
        return _emit('dados_invalidos', 4, motivo='feed_log_ausente')
    resubs, reconnects, ticks = lido

    por_symbol = {}
    for ev in resubs:
        s = ev.get('symbol') or '?'
        por_symbol[s] = por_symbol.get(s, 0) + 1
    monos = sorted(ev['monotonic_s'] for ev in resubs
                   if type(ev.get('monotonic_s')) in (int, float))
    intervalos = [round(monos[k] - monos[k - 1], 3)
                  for k in range(1, len(monos))]
    resumo = dict(
        resubscribes=dict(
            total=len(resubs), por_symbol=por_symbol,
            intervalo_min_s=(min(intervalos) if intervalos else None),
            intervalo_p50_s=(_p50(intervalos) if intervalos else None),
            intervalo_max_s=(max(intervalos) if intervalos else None),
            intervalos_s=intervalos),
        feed_reconnect_eventos=len(reconnects),
        feed_ticks_por_symbol=ticks)

    # comparacao resubscribe x contador (o achado do Driver 12:40):
    # subcontagem = resubscribes sem FEED_RECONNECT correspondente.
    resumo['subcontagem_do_contador'] = max(
        0, len(resubs) - len(reconnects))

    if args.feed_diag is not None:
        try:
            with open(args.feed_diag, encoding='utf-8') as fh:
                diag = json.load(fh)
        except (OSError, ValueError, TypeError):
            return _emit('dados_invalidos', 4, motivo='feed_diag_invalido')
        if type(diag) is not dict:
            return _emit('dados_invalidos', 4, motivo='feed_diag_invalido')
        trilha = diag.get('reconnect_attempts')
        classes = {}
        fases = {}
        waits = []
        if type(trilha) is list:
            for t in trilha:
                if type(t) is not dict:
                    continue
                c = t.get('error_class') or '?'
                classes[c] = classes.get(c, 0) + 1
                f = t.get('phase') or '?'
                fases[f] = fases.get(f, 0) + 1
                if type(t.get('wait_s')) in (int, float):
                    waits.append(t['wait_s'])
        resets = diag.get('episode_resets')
        gaps = diag.get('last_gap') or diag.get('tick_gaps')
        resumo['diag'] = dict(
            tentativas=len(trilha) if type(trilha) is list else 0,
            error_classes=classes, fases=fases,
            wait_total_s=(round(sum(waits), 3) if waits else None),
            episode_resets=(len(resets) if type(resets) is list else 0),
            close_code=diag.get('close_code'),
            close_reason=diag.get('close_reason'),
            ws_close_codigo=diag.get('ws_close_codigo'),
            gap_ticks=gaps)
    return _emit('ok', 0, **resumo)


if __name__ == '__main__':
    sys.exit(main())
