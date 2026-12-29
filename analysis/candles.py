"""Download de candles M15 da Deriv + armazenamento local (item 4).

Baixa candles fechados via WebSocket `ticks_history` — o MESMO formato
que o motor usa em `engine/backtest/job.py::_coleta` (prova que funciona
no PC) — e grava em `analysis/dados/<symbol>.json`, no mesmo formato do
cache do motor: lista de `[epoch, open, high, low, close]`.

    python3 analysis/candles.py [--pares frxEURUSD,...] [--saida DIR]
                                [--dias 182] [--end latest]

Saida: 0 = ok, 1 = erro de rede/dados, 2 = argumentos invalidos.

Endpoint: o WebSocket publico do motor (sem app_id, so leitura de dados de
mercado). O endpoint antigo ws.derivws.com/websockets/v3 devolve HTTP 520.
O publico devolve no maximo ~1400 candles por request, entao a paginacao
anda pra tras ate cobrir `dias`. O primeiro candle de uma pagina pode vir
desalinhado (parcial) e e descartado. Buraco so e aceito se for fechamento
de fim de semana ou feriado de mercado fechado do forex (regras estritas
em `_buraco_fim_de_semana` e `_buraco_feriado`); qualquer outro buraco
e erro, sem vela inventada.

Fail-closed: qualquer falha de rede ou resposta invalida e erro claro;
NUNCA se inventa candle. Erro transitorio de conexao (handshake
rejeitado com HTTP 429, rede, timeout) e retentado por pagina com
backoff exponencial + jitter respeitando o header Retry-After (ate 5
tentativas; o nightly morre em ~1 min se a primeira conexao for
rejeitada); erro de dados nunca e retentado. As chamadas por par sao
espacadas (ESPACO_ENTRE_PARES_S) para nao bater no rate limit.
Arquivo local invalido tambem e erro, nunca ignorado em silencio.
O ultimo candle da pagina mais recente e descartado (incompleto,
como o motor faz com `rows[:-1]`).

FORA por desenho: agentes LLM, Atlas e TimeMachine. Nunca escreve em
agents-memory, nunca alimenta aprendizado, nunca toca no motor.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import logging
import math
import os
import random
import sys
import time
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from engine.backtest.job import PARES_25

WS_URL = 'wss://api.derivws.com/trading/v1/options/ws/public'  # publico do motor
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


def _segundos_da_semana(epoch):
    """Segundos desde a segunda 00:00 UTC da semana do epoch."""
    t = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)
    return t.weekday() * 86400 + t.hour * 3600 + t.minute * 60 + t.second


def _buraco_fim_de_semana(ultimo, proximo):
    """True so se o buraco entre dois candles e um fim de semana do forex.

    Regra estrita (UTC): o buraco comeca (ultimo + 900) na sexta entre
    20:00 e 22:00, termina (proximo) entre domingo 20:00 e segunda 01:00
    e dura de 46 h a 52 h. Qualquer outro buraco (queda, meio de semana)
    NAO e fim de semana; feriado tem regra propria em `_buraco_feriado`.
    """
    inicio = ultimo + GRANULARIDADE_S
    duracao = proximo - inicio
    if not 46 * 3600 <= duracao <= 52 * 3600:
        return False
    s_ini = _segundos_da_semana(inicio)
    s_fim = _segundos_da_semana(proximo)
    if not 4 * 86400 + 20 * 3600 <= s_ini <= 4 * 86400 + 22 * 3600:
        return False
    return s_fim >= 6 * 86400 + 20 * 3600 or s_fim <= 3600


# Feriados em que o forex fecha de verdade no calendario da corretora:
# Natal (25/12) e Ano Novo (01/01), com fechamento antecipado as 22:00
# GMT da vespera. Sao os unicos: nos demais feriados (Sexta Santa,
# Boxing Day, Thanksgiving etc.) o forex ABRE, so com liquidez fina, e
# buraco neles continua sendo erro.
_FERIADOS_MERCADO_FECHADO = ((12, 25), (1, 1))


def _buraco_feriado(ultimo, proximo):
    """True so se o buraco e o fechamento de Natal/Ano Novo do forex.

    Regra estrita (UTC/GMT, horario do calendario da corretora):
    feriado de terca a sabado -> o buraco comeca as 22:15 da vespera
    (ultimo candle 22:00, fechamento antecipado) e termina as 00:00 do
    proximo dia util, pulando o fim de semana; feriado na segunda ->
    emenda no fim de semana (comeca na janela de fechamento de sexta,
    20:00-22:00, e termina terca 00:00); feriado no domingo ja e fim
    de semana normal. Qualquer desvio (comecar antes do fechamento,
    reabrir depois das 00:00) NAO e feriado: e queda, e segue erro.
    Nenhuma vela e inventada: o buraco so e reconhecido como esperado.
    """
    inicio = ultimo + GRANULARIDADE_S
    t_ini = datetime.datetime.fromtimestamp(inicio, datetime.timezone.utc)
    t_fim = datetime.datetime.fromtimestamp(proximo, datetime.timezone.utc)
    if (t_fim.hour, t_fim.minute, t_fim.second) != (0, 0, 0):
        return False
    for ano in (t_ini.year, t_fim.year):
        for mes, dia in _FERIADOS_MERCADO_FECHADO:
            feriado = datetime.date(ano, mes, dia)
            if feriado.weekday() == 6:
                continue  # domingo: o fim de semana normal ja cobre
            reabre = feriado + datetime.timedelta(days=1)
            while reabre.weekday() >= 5 or (reabre.month, reabre.day) \
                    in _FERIADOS_MERCADO_FECHADO:
                reabre += datetime.timedelta(days=1)
            if t_fim.date() != reabre:
                continue
            if feriado.weekday() == 0:
                sexta = feriado - datetime.timedelta(days=3)
                s_ini = _segundos_da_semana(inicio)
                return (t_ini.date() == sexta
                        and 4 * 86400 + 20 * 3600 <= s_ini
                        <= 4 * 86400 + 22 * 3600)
            vespera = feriado - datetime.timedelta(days=1)
            return (t_ini.date() == vespera
                    and (t_ini.hour, t_ini.minute, t_ini.second)
                    == (22, 15, 0))
    return False


def _buraco_esperado(ultimo, proximo):
    """Buraco de mercado fechado: fim de semana ou feriado do calendario."""
    return (_buraco_fim_de_semana(ultimo, proximo)
            or _buraco_feriado(ultimo, proximo))


def resumo_candles(rows):
    """Resumo de candles ja validados: n, primeiro, ultimo, buracos.

    `fins_de_semana` conta os buracos de mercado fechado aceitos (fim
    de semana e feriado do calendario); `outros_buracos` e sempre 0
    (qualquer outro buraco e erro).
    """
    rows = valida_candles(rows)
    fins = sum(1 for a, b in zip(rows, rows[1:])
               if b[0] - a[0] != GRANULARIDADE_S)
    return {'n': len(rows), 'primeiro': rows[0][0], 'ultimo': rows[-1][0],
            'fins_de_semana': fins, 'outros_buracos': 0}


def valida_candles(rows):
    """Valida lista de [epoch, o, h, l, c] M15; erro em vez de ignorar.

    Regras: nao vazia; epochs inteiros, multiplos de 900, estritamente
    crescentes com passo de 900 (sem duplicata; buraco so se for fim de
    semana ou feriado de mercado fechado do forex);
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
            if epoch - anterior != GRANULARIDADE_S \
                    and not _buraco_esperado(anterior, epoch):
                raise ValueError('buraco_fora_de_fim_de_semana')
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
    if out and out[0][0] % GRANULARIDADE_S != 0:
        out = out[1:]  # primeiro candle parcial, desalinhado
    return out


# Retry de conexao por pagina: o handshake do WebSocket publico e
# rejeitado com HTTP 429 quando o IP de saida do Actions esta saturado
# (nightly 09/12). Backoff exponencial com jitter, respeitando o header
# Retry-After do 429; esgotadas as tentativas, fail-closed.
TENTATIVAS_PAGINA = 5  # 1 tentativa + 4 retries
ESPERA_BASE_S = 20.0  # base do backoff (tentativa 1: 20s, 2: 40s, ...)
ESPERA_MAX_S = 300.0  # teto do backoff exponencial
ESPACO_ENTRE_PARES_S = 2.0  # pausa entre pares em baixa_pares


def _retry_after_segundos(exc):
    """Segundos do header Retry-After do 429, ou None.

    So a forma em segundos e honrada; data HTTP ou valor invalido
    devolve None (cai no backoff)."""
    resp = getattr(exc, 'response', None)
    headers = getattr(resp, 'headers', None)
    if headers is None:
        return None
    get = getattr(headers, 'get', None)
    if get is None:
        return None
    valor = get('Retry-After')
    try:
        segundos = float(valor)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(segundos) or segundos < 0:
        return None
    return segundos


def _espera_retry(tentativa, exc=None):
    """Espera antes do retry da tentativa `tentativa` (0-based).

    Backoff exponencial com jitter (base * 2**tentativa, teto
    ESPERA_MAX_S, jitter uniforme 0.5-1.0). O Retry-After, se presente
    e valido, e piso: a espera nunca e menor que ele."""
    base = min(ESPERA_BASE_S * (2 ** tentativa), ESPERA_MAX_S)
    espera = base * random.uniform(0.5, 1.0)
    retry_after = _retry_after_segundos(exc) if exc is not None else None
    if retry_after is not None:
        espera = max(espera, retry_after)
    return espera


def _erro_transitorio(exc):
    """True se a falha e de conexao e vale retry (handshake rejeitado,
    rede, timeout). ValueError (dados/validacao) nunca e transitorio."""
    return isinstance(exc, (InvalidStatus, OSError, asyncio.TimeoutError))


async def _pagina_com_retry(conectar, symbol, fim, count, dormir=None):
    """Uma pagina do ticks_history com retry de erro transitorio.

    Cada tentativa abre uma conexao nova (o handshake pode ser rejeitado
    com 429). Esgotadas as tentativas, a excecao sobe (fail-closed).
    `dormir` e o sleep injetavel (testes); padrao asyncio.sleep."""
    dormir = asyncio.sleep if dormir is None else dormir
    ultimo = None
    for tentativa in range(TENTATIVAS_PAGINA):
        try:
            async with conectar(WS_URL, open_timeout=25, close_timeout=5,
                                max_size=4194304) as ws:
                return await _pagina(ws, symbol, fim, count)
        except Exception as exc:
            if not _erro_transitorio(exc):
                raise
            ultimo = exc
            if tentativa < TENTATIVAS_PAGINA - 1:
                await dormir(_espera_retry(tentativa, exc))
    raise ultimo


def _loga_lacunas_recusadas(symbol, rows):
    """Diagnostico apos recusa: nao modifica, preenche ou revalida candles."""
    logger = logging.getLogger(__name__)
    total = 0
    for anterior, proximo in zip(rows, rows[1:]):
        a, b = anterior[0], proximo[0]
        if (type(a) is not int or type(b) is not int
                or a % GRANULARIDADE_S or b % GRANULARIDADE_S
                or b - a <= GRANULARIDADE_S):
            continue
        if not _buraco_esperado(a, b):
            total += 1
            inicio = a + GRANULARIDADE_S
            tamanho = b - inicio
            logger.warning(
                'buraco_fora_de_fim_de_semana par=%s epoch_inicio=%d '
                'epoch_fim_exclusivo=%d tamanho_s=%d velas_esperadas=%d velas_recebidas=0',
                symbol, inicio, b, tamanho, tamanho // GRANULARIDADE_S)

    logger.warning('resumo_lacunas_candles par=%s total_lacunas_recusadas=%d',
                   symbol, total)

async def baixa_par(symbol, diretorio, *, end='latest', dias=DIAS_PADRAO,
                    count=COUNT_MAX, conectar=None, agora=None, dormir=None):
    """Baixa 6 meses de M15 de um par, pagina pra tras, e grava local.

    Paginas de ate `count` candles; cada pagina seguinte usa
    `end = epoch_mais_antigo - 900` (sem sobreposicao, sem buraco — a
    continuidade e validada no conjunto final). Para quando o candle
    mais antigo cobre `dias`; pagina sem avanco e erro. `conectar` e o
    `connect` do websockets
    (injetavel nos testes); `agora` e o epoch de referencia; `dormir` e
    o sleep do retry (injetavel nos testes; padrao asyncio.sleep).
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
    limite = None
    max_paginas = (dias * 86400) // (GRANULARIDADE_S * 100) + 2
    for _ in range(max_paginas):
        pagina = await _pagina_com_retry(conectar, symbol, fim, count,
                                         dormir=dormir)
        if primeira and fim == 'latest':
            pagina = pagina[:-1]  # ultimo candle incompleto, como o motor
        primeira = False
        if not pagina:
            raise ValueError('sem_velas')
        todas.extend(pagina)
        mais_antigo = min(r[0] for r in pagina)
        if limite is not None and mais_antigo >= limite:
            raise ValueError('paginacao_sem_avanco')
        limite = mais_antigo
        if mais_antigo <= alvo:
            break
        fim = mais_antigo - GRANULARIDADE_S
    else:
        raise ValueError('paginacao_sem_fim')
    ordenadas = sorted(todas)
    try:
        rows = valida_candles(ordenadas)  # duplicata/buraco = erro
    except ValueError as exc:
        if str(exc) == 'buraco_fora_de_fim_de_semana':
            _loga_lacunas_recusadas(symbol, ordenadas)
        raise
    salva_candles(diretorio, symbol, rows)
    return rows


async def baixa_pares(symbols, diretorio, **kw):
    """Baixa cada par em sequencia; a primeira falha aborta (fail-closed).

    Pausa ESPACO_ENTRE_PARES_S entre pares para nao bater no rate limit
    do handshake (o 429 do nightly 09/12). `dormir` em `kw` e o sleep
    injetavel (testes); padrao asyncio.sleep."""
    dormir = kw.get('dormir') or asyncio.sleep
    out = {}
    for i, s in enumerate(symbols):
        if i > 0:
            await dormir(ESPACO_ENTRE_PARES_S)
        out[s] = len(await baixa_par(s, diretorio, **kw))
    return out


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
        r = resumo_candles(carrega_candles(args.saida, s))
        print('candles: %s: primeiro=%d ultimo=%d fins_de_semana=%d '
              'outros_buracos=%d' % (s, r['primeiro'], r['ultimo'],
                                     r['fins_de_semana'],
                                     r['outros_buracos']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
