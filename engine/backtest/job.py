"""Job do backtest sob demanda (botao 'Rodar backtest'). Processo
SEPARADO e leve; so leitura do runner. Escreve APENAS em
<work_root>/backtest/ (estado.json atomico, velas/ cache proprio do
backtest). NUNCA toca agents-memory, perfil nem motor; resultado nunca
entra no aprendizado.

  python -m engine.backtest.job <work_root> [--grafico]
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

PARES_25 = (
    'frxAUDCAD', 'frxAUDCHF', 'frxAUDJPY', 'frxAUDNZD', 'frxAUDUSD',
    'frxEURAUD', 'frxEURCAD', 'frxEURCHF', 'frxEURGBP', 'frxEURJPY',
    'frxEURNZD', 'frxEURUSD', 'frxGBPAUD', 'frxGBPCAD', 'frxGBPCHF',
    'frxGBPJPY', 'frxGBPNZD', 'frxGBPUSD', 'frxNZDJPY', 'frxNZDUSD',
    'frxUSDCAD', 'frxUSDCHF', 'frxUSDJPY', 'frxUSDMXN', 'frxUSDPLN')
CACHE_MAX_S = 24 * 3600
ESTADO_STALE_S = 15 * 60
WS = 'wss://ws.derivws.com/websockets/v3?app_id=1089'


def _estado_path(work_root):
    return Path(work_root) / 'backtest' / 'estado.json'


def le_estado(work_root):
    try:
        d = json.loads(_estado_path(work_root).read_text(encoding='utf-8'))
        return d if type(d) is dict else None
    except (OSError, ValueError):
        return None


def grava_estado(work_root, estado):
    p = _estado_path(work_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(estado, allow_nan=False, sort_keys=True),
                   encoding='utf-8')
    os.replace(tmp, p)


def rodando(work_root, agora=None):
    """True se ha job em andamento e recente (estado velho = travado)."""
    e = le_estado(work_root)
    agora = time.time() if agora is None else agora
    return (type(e) is dict and e.get('estado') == 'rodando'
            and type(e.get('atualizado')) in (int, float)
            and agora - e['atualizado'] < ESTADO_STALE_S)


async def _coleta(symbols, pasta, agora):
    from websockets.asyncio.client import connect
    pasta.mkdir(parents=True, exist_ok=True)
    falhou = []
    seguidas = 0
    for s in symbols:
        if seguidas >= 3:  # rede fora: nao gasta minutos em timeouts
            falhou.append(s)
            continue
        arq = pasta / ('%s.json' % s)
        try:
            if agora - arq.stat().st_mtime < CACHE_MAX_S:
                continue
        except OSError:
            pass
        try:
            req = {'ticks_history': s, 'adjust_start_time': 1,
                   'count': 5000, 'end': 'latest', 'granularity': 900,
                   'style': 'candles'}
            async with connect(WS, open_timeout=25, close_timeout=5,
                               max_size=4194304) as ws:
                await ws.send(json.dumps(req))
                import asyncio
                resp = json.loads(await asyncio.wait_for(ws.recv(), 30))
            rows = resp.get('candles') if type(resp) is dict else None
            if type(rows) is not list or len(rows) < 201:
                raise ValueError('sem_velas')
            fecha = [[r['epoch'], r['open'], r['high'], r['low'],
                      r['close']] for r in rows[:-1]]
            tmp = arq.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(fecha), encoding='utf-8')
            os.replace(tmp, arq)
            seguidas = 0
        except Exception:
            falhou.append(s)
            seguidas += 1
    return falhou


def executa(work_root, grafico=False, coleta=None, agora=time.time):
    """Roda o backtest e grava estado.json. coleta=None usa o WS publico."""
    import asyncio
    from engine.backtest import backtest_m15 as bt, payout_map
    from engine import reporting_desempenho as rd
    base = {'estado': 'rodando', 'feito': 0, 'total': len(PARES_25),
            'par': None, 'grafico': bool(grafico),
            'iniciado': int(agora()), 'atualizado': int(agora())}
    grava_estado(work_root, base)
    try:
        pasta = Path(work_root) / 'backtest' / 'velas'
        base['fase'] = 'coleta'
        grava_estado(work_root, base)
        falhou = (coleta or (lambda s, p, a: asyncio.run(_coleta(s, p, a))))(
            PARES_25, pasta, agora())
        cands = bt.carrega_dir(pasta)
        cands = {k: v for k, v in cands.items() if k in PARES_25}
        if not cands:
            raise RuntimeError('sem_velas')
        ops = rd.carregar_ops(Path(work_root) / 'ops')
        mapa, fontes, padrao = payout_map.monta(work_root, PARES_25, ops,
                                              usar_seletor=False)

        def prog(k, n, par):
            base.update({'fase': 'simulacao', 'feito': k, 'total': n,
                         'par': par, 'atualizado': int(agora())})
            grava_estado(work_root, base)
        r = bt.roda(cands, payouts=mapa, fontes=fontes,
                    payout=payout_map.PAYOUT_PADRAO,
                    grafico_ultimas=(600 if grafico else 0), progresso=prog)
        r['coleta_falhou'] = sorted(falhou or [])
        r['fontes_payout'] = fontes
        # Ordem registrada 03/12: relata quantos pares cairam no padrao
        # 1.75 (sem log por borda/seletor/registro).
        r['payout_padrao_pares'] = sorted(padrao)
        r['payout_padrao_n'] = len(padrao)
        r = json.loads(json.dumps(r, allow_nan=False))
        base.update({'estado': 'ok', 'fase': 'fim', 'par': None,
                     'feito': base['total'], 'resultado': r,
                     'atualizado': int(agora())})
    except Exception as exc:
        base.update({'estado': 'erro', 'erro': type(exc).__name__,
                     'atualizado': int(agora())})
    grava_estado(work_root, base)
    return base


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a:
        return 2
    executa(a[0], grafico='--grafico' in a[1:])
    return 0


if __name__ == '__main__':
    sys.exit(main())
