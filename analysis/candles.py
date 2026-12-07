"""Download de candles M15 da Deriv + armazenamento local (item 4).

Baixa candles fechados via WebSocket `ticks_history` — o MESMO formato
que o motor usa em `engine/backtest/job.py::_coleta` (prova que funciona
no PC) — e grava em `analysis/dados/<symbol>.json`, no mesmo formato do
cache do motor: lista de `[epoch, open, high, low, close]`.

    python3 analysis/candles.py [--pares frxEURUSD,...] [--saida DIR]
                                [--dias 182] [--end latest]

Saida: 0 = ok, 1 = erro de rede/dados, 2 = argumentos invalidos.

Status honesto (06/12/2026): o download NAO foi validado ao vivo a
partir desta VM — a Deriv REST nao tem endpoint de candles (404) e o
WebSocket devolve HTTP 520 daqui (egress bloqueado, nao e problema de
app_id). O primeiro download real tem que rodar de um ambiente com
acesso WebSocket a Deriv (PC da recepcao / Cloud Shell / maquina do
usuario). Aqui ele e validado com WebSocket mockado nos testes.

Fail-closed: qualquer falha de rede ou resposta invalida e erro claro;
NUNCA se inventa candle. Arquivo local invalido tambem e erro, nunca
ignorado em silencio. O ultimo candle da pagina mais recente e
descartado (incompleto, como o motor faz com `rows[:-1]`).

FORA por desenho: agentes LLM, Atlas e TimeMachine. Nunca escreve em
agents-memory, nunca alimenta aprendizado, nunca toca no motor.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path

from websockets.asyncio.client import connect

from engine.backtest.job import PARES_25

WS_URL = ('wss://ws.derivws.com/websockets/v3'
          '?app_id=34YSM5ltRRCowl5WA0J7w')  # App-ID registrado "Omni Day Trade"
GRANULARIDADE_S = 900  # M15
COUNT_MAX = 5000  # maximo por request do ticks_history
DIAS_PADRAO = 182  # ~6 meses corridos (~12.500 candles uteis: forex fecha fds)
AVISO = ('Candles M15 da Deriv (ticks_history). Resultado historico, '
         'NAO e garantia e NUNCA entra no aprendizado.')


def _requisicao(symbol, end, count):
    """Request ticks_history no formato do motor."""
    return {'ticks_history': symbol, 'adjust_start_time': 1,
            'count': count, 'end': end, 'granularity': GRANULARIDADE_S,
            'style': 'candles'}


def _numero(v):
    return type(v) in (int, float) and math.isfinite(v)


def valida_candles(rows):
    """Valida lista de [epoch, o, h, l, c] M15; erro em vez de ignorar.

    Regras: nao vazia; epochs inteiros, multiplos de 900, estritamente
    crescentes com passo exato de 900 (sem duplicata nem buraco);
    OHLC finitos com high >= max(open, close) >= min(open, close) >= low.
    Devolve a lista normalizada (listas de [int, float x4]).
    """
    if type(rows) is not list or not rows:
        raise ValueError('velas_vazias')
    out = []
    anterior = None
    for r in rows:
        if type(r) not in (list, tuple) or len(r) != 5:
            raise ValueError('vela_invalida')
        epoch, o, h, l, c = r
        if type(epoch) is not int or isinstance(epoch, bool) \
                or epoch % GRANULARIDADE_S != 0:
            raise ValueError('epoch_invalido')
        if anterior is not None:
            if epoch <= anterior:
                raise ValueError('vela_duplicada_ou_desordenada')
            if epoch - anterior != GRANULARIDADE_S:
                raise ValueError('buraco_nas_velas')
        if not all(_numero(v) for v in (o, h, l, c)):
            raise ValueError('ohlc_invalido')
        if not (h >= max(o, c) and l <= min(o, c) and h >= l):
            raise ValueError('ohlc_inconsistente')
        out.append([epoch, float(o), float(h), float(l), float(c)])
        anterior = epoch
    return out


def salva_candles(diretorio, symbol, rows):
    """Grava <diretorio>/<symbol>.json (atomico: tmp + os.replace)."""
    rows = valida_candles(rows)
    diretorio = Path(diretorio)
    diretorio.mkdir(parents=True, exist_ok=True)
    arq = diretorio / ('%s.json' % symbol)
    tmp = arq.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(rows), encoding='utf-8')
    os.replace(tmp, arq)
    return arq


def carrega_candles(diretorio, symbol):
    """Le e valida <diretorio>/<symbol>.json; arquivo invalido = erro."""
    arq = Path(diretorio) / ('%s.json' % symbol)
    if arq.is_symlink():
        raise ValueError('symlink_forbidden')
    try:
        rows = json.loads(arq.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError('candles_invalidos: %s' % exc) from exc
    try:
        return valida_candles(rows)
    except ValueError as exc:
        raise ValueError('candles_invalidos: %s' % exc) from exc


def carrega_todos(diretorio, pares=None):
    """{symbol: rows} do diretorio; par pedido sem arquivo = erro."""
    diretorio = Path(diretorio)
    if pares is None:
        pares = [p.stem for p in sorted(diretorio.glob('*.json'))]
    return {s: carrega_candles(diretorio, s) for s in pares}


async def _pagina(ws, symbol, end, count):
    """Uma pagina do ticks_history; resposta invalida = erro, sem dado."""
    await ws.send(json.dumps(_requisicao(symbol, end, count)))
    resp = json.loads(await asyncio.wait_for(ws.recv(), 30))
    if type(resp) is not dict:
        raise ValueError('resposta_invalida')
    erro = resp.get('error')
    if erro:
        raise ValueError('erro_deriv: %s' % erro)
    rows = resp.get('candles')
    if type(rows) is not list or not rows:
        raise ValueError('sem_velas')
    out = []
    for r in rows:
        if type(r) is not dict:
            raise ValueError('vela_invalida')
        try:
            out.append([int(r['epoch']), r['open'], r['high'], r['low'],
                        r['close']])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('vela_invalida') from exc
    return out


async def baixa_par(symbol, diretorio, *, end='latest', dias=DIAS_PADRAO,
                    count=COUNT_MAX, conectar=None, agora=None):
    """Baixa 6 meses de M15 de um par, pagina pra tras, e grava local.

    Paginas de ate `count` candles; cada pagina seguinte usa
    `end = epoch_mais_antigo - 900` (sem sobreposicao, sem buraco — a
    continuidade e validada no conjunto final). Para quando o candle
    mais antigo cobre `dias` ou a Deriv devolve menos que `count`
    (fim do historico). `conectar` e o `connect` do websockets
    (injetavel nos testes); `agora` e o epoch de referencia.
    """
    if symbol not in PARES_25:
        raise ValueError('par_desconhecido: %s' % symbol)
    if dias <= 0 or count <= 0 or count > COUNT_MAX:
        raise ValueError('parametro_invalido')
    agora = int(time.time()) if agora is None else int(agora)
    alvo = (agora - dias * 86400) // GRANULARIDADE_S * GRANULARIDADE_S
    conectar = connect if conectar is None else conectar
    todas = []
    fim = end
    primeira = True
    max_paginas = (dias * 86400) // (count * GRANULARIDADE_S) + 2
    for _ in range(max_paginas):
        async with conectar(WS_URL, open_timeout=25, close_timeout=5,
                            max_size=4194304) as ws:
            pagina = await _pagina(ws, symbol, fim, count)
        n_pagina = len(pagina)  # antes do descarte do candle incompleto
        if primeira and fim == 'latest':
            pagina = pagina[:-1]  # ultimo candle incompleto, como o motor
        primeira = False
        if not pagina:
            raise ValueError('sem_velas')
        todas.extend(pagina)
        mais_antigo = min(r[0] for r in pagina)
        if mais_antigo <= alvo or n_pagina < count:
            break
        fim = mais_antigo - GRANULARIDADE_S
    else:
        raise ValueError('paginacao_sem_fim')
    rows = valida_candles(sorted(todas))  # duplicata/buraco = erro
    salva_candles(diretorio, symbol, rows)
    return rows


async def baixa_pares(symbols, diretorio, **kw):
    """Baixa cada par em sequencia; a primeira falha aborta (fail-closed)."""
    return {s: len(await baixa_par(s, diretorio, **kw))
            for s in symbols}


def main(argv=None) -> int:
    """CLI: python3 analysis/candles.py [--pares ...] [--saida DIR].

    Saida 0 = ok, 1 = erro de rede/dados, 2 = argumentos invalidos.
    """
    parser = argparse.ArgumentParser(
        description='Baixa candles M15 da Deriv para analysis/dados/.')
    parser.add_argument('--pares', default='frxEURUSD',
                        help='pares separados por virgula (padrao: frxEURUSD)')
    parser.add_argument('--saida', default='analysis/dados',
                        help='diretorio dos candles (padrao: analysis/dados)')
    parser.add_argument('--dias', type=int, default=DIAS_PADRAO,
                        help='quantos dias pra tras (padrao: 182)')
    parser.add_argument('--end', default='latest',
                        help="fim da janela ('latest' ou epoch; padrao: latest)")
    args = parser.parse_args(argv)
    pares = [p.strip() for p in args.pares.split(',') if p.strip()]
    if not pares or any(p not in PARES_25 for p in pares):
        print('candles: erro: par desconhecido (use PARES_25 do motor)',
              file=sys.stderr)
        return 2
    if args.dias <= 0:
        print('candles: erro: --dias precisa ser positivo', file=sys.stderr)
        return 2
    end = args.end
    if end != 'latest':
        try:
            end = int(end)
        except ValueError:
            print('candles: erro: --end precisa ser latest ou epoch',
                  file=sys.stderr)
            return 2
    try:
        n = asyncio.run(baixa_pares(pares, args.saida, end=end,
                                    dias=args.dias))
    except (OSError, ValueError, asyncio.TimeoutError) as exc:
        print('candles: erro: %s' % exc, file=sys.stderr)
        return 1
    for s, total in n.items():
        print('candles: %s: %d velas em %s' % (s, total, args.saida))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
