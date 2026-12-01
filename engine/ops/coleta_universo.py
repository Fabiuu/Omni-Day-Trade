"""Coletor PUBLICO do universo forex (pacote 6, prioridade 1). OPT-IN.

Flag ODT_COLETA_UNIVERSO=1 (OFF por padrao). So dados publicos da Deriv:
sem token, sem authorize, sem conta, sem ordem. Os unicos frames enviados
sao {'ticks': par, 'subscribe': 1, 'req_id': n}.

Desenho (decisões registradas):
- Pares: FOREX_UNIVERSE_20261112 (25). Env so pode REDUZIR a lista.
- UM websocket, 1 subscribe a cada 2 s (conservador). O teto de assinaturas
  por conexao (100) e HIPOTESE nao verificada: o coletor recusa lista maior
  que o teto em vez de abrir mais conexoes, e o escalonamento fica.
- Escrita: um sqlite so, coluna symbol, WAL, indice (symbol, epoch), chave
  unica (symbol, epoch, quote) para nao duplicar tick.
- Candles de 60 s FECHADOS, gravados so depois que o minuto fechou, no
  formato lido por engine/data/history_repository (tabela candles com
  symbol, granularity_s, epoch, open, high, low, close) mais tick_count e
  complete (0 = faltou tick: inicio/fim/lacuna de 30 s). Incompleto e SO
  flag: candle nunca e descartado, quem consome decide. Tick atrasado de
  minuto ja fechado reescreve o candle por ate 2 min apos o fim do minuto
  (o seletor le candle fechado: reescrever tarde mudaria o que foi decidido);
  alem disso fica so na tabela ticks (cru). Coluna revision: 0 na primeira
  gravacao, +1 a cada reescrita (auditoria).
- Recusas: escada duravel existente (coleta_publica_escada). RateLimit e
  qualquer codigo desconhecido travam na hora. Nunca insiste.
- Um escritor por arquivo (lock de kernel). Leitores abrem em mode=ro.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import ssl
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.ops.coleta_publica_deriv import (
    ENDPOINT, MARKET_CLOSED_REFUSAL_SHA256, MAX_BYTES, MODE, Refused,
    SessionRefused, TransportLost, _error_code)
from engine.ops.coleta_publica_escada import RefusalLadder, TRANSIENT_CODES

FLAG = 'ODT_COLETA_UNIVERSO'
ENV_PARES = 'ODT_COLETA_UNIVERSO_PARES'
GRAN_S = 60
SUBSCRIBE_INTERVAL_S = 2.0
MAX_ASSINATURAS_POR_CONEXAO = 100   # hipotese do dono, nao verificada
REQ_ID_BASE = 100
TOL_INICIO_S = 10
TOL_FIM_S = 10
TOL_LACUNA_S = 30   # forex de madrugada tem tick esparso (relay 13:21)
RETENCAO_S = 120    # segundos APOS o fim do minuto em que tick atrasado ainda reescreve o candle
IDLE_S = 60
MAX_FALHAS_SEGUIDAS = 20
DELAYS_RECONEXAO_S = (5, 15, 60)
DB_NOME = 'universo-forex-60s-v1.sqlite'

DDL = (
    'CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS ticks(symbol TEXT NOT NULL, epoch INTEGER NOT NULL,'
    ' quote TEXT NOT NULL, receipt REAL NOT NULL,'
    ' UNIQUE(symbol, epoch, quote))',
    'CREATE INDEX IF NOT EXISTS ix_ticks_symbol_epoch ON ticks(symbol, epoch)',
    'CREATE TABLE IF NOT EXISTS candles(symbol TEXT NOT NULL,'
    ' granularity_s INTEGER NOT NULL, epoch INTEGER NOT NULL,'
    ' open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,'
    ' close REAL NOT NULL, tick_count INTEGER NOT NULL, complete INTEGER NOT NULL,'
    ' revision INTEGER NOT NULL DEFAULT 0,'
    ' PRIMARY KEY(symbol, granularity_s, epoch))',
    'CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,'
    ' ts REAL NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)',
)


def ligado(env=None) -> bool:
    e = os.environ if env is None else env
    return e.get(FLAG) == '1'


def lista_de_pares(env=None):
    """Universo de 25 pares; a env so pode reduzir, nunca ampliar."""
    e = os.environ if env is None else env
    bruto = (e.get(ENV_PARES) or '').strip()
    if not bruto:
        return sorted(FOREX_UNIVERSE_20261112)
    pedidos = [p.strip() for p in bruto.split(',') if p.strip()]
    fora = [p for p in pedidos if p not in FOREX_UNIVERSE_20261112]
    if fora or len(set(pedidos)) != len(pedidos):
        raise Refused('PAR_FORA_DO_UNIVERSO')
    return sorted(pedidos)


# ---------------------------------------------------------------- agregador

class Agregador60:
    """Ticks -> candles de 60 s. Um candle so sai DEPOIS que o minuto fechou
    (fecha_ate). Candle nunca e descartado: tick atrasado de minuto fechado
    (ate RETENCAO_S) reabre o estado e o candle e reemitido atualizado."""

    def __init__(self, grace_s=2):
        self._abertos = {}
        self._recentes = {}      # (symbol, minuto) -> estado de candle fechado
        self._grace = grace_s
        self.max_epoch = 0
        self.atrasados = 0       # atrasados alem da retencao (so no cru)
        self.atualizados = 0

    @staticmethod
    def _novo(epoch, quote):
        return {'o': quote, 'h': quote, 'l': quote, 'c': quote, 'n': 1,
                'first': epoch, 'last': epoch, 'gap': 0, 'rev': 0}

    @staticmethod
    def _soma(c, epoch, quote):
        if epoch >= c['last']:
            c['gap'] = max(c['gap'], epoch - c['last'])
            c['last'] = epoch
            c['c'] = quote
        if epoch < c['first']:
            c['gap'] = max(c['gap'], c['first'] - epoch)
            c['first'] = epoch
            c['o'] = quote
        c['h'] = max(c['h'], quote)
        c['l'] = min(c['l'], quote)
        c['n'] += 1

    def tick(self, symbol, epoch, quote):
        m = epoch - epoch % GRAN_S
        ref = self.max_epoch
        self.max_epoch = max(self.max_epoch, epoch)
        c = self._abertos.get((symbol, m))
        if c is not None:
            self._soma(c, epoch, quote)
            return
        r = self._recentes.get((symbol, m))
        if r is not None:
            self._soma(r, epoch, quote)
            r['rev'] += 1
            self._abertos[(symbol, m)] = r      # reemite na proxima rodada
            self.atualizados += 1
            return
        if m + GRAN_S + RETENCAO_S < ref:
            # alem da retencao nao ha estado para reescrever sem risco de
            # trocar um candle completo por um parcial: fica so no cru
            self.atrasados += 1
            return
        self._abertos[(symbol, m)] = self._novo(epoch, quote)

    def fecha_ate(self, ref_epoch):
        """Fecha todo minuto cujo fim + grace <= ref_epoch. Devolve candles
        (inclui os reemitidos por tick atrasado)."""
        saida = []
        for (sym, m) in sorted(self._abertos, key=lambda k: (k[1], k[0])):
            if m + GRAN_S + self._grace > ref_epoch:
                continue
            c = self._abertos.pop((sym, m))
            self._recentes[(sym, m)] = c
            completo = (c['first'] - m <= TOL_INICIO_S
                        and (m + GRAN_S - 1) - c['last'] <= TOL_FIM_S
                        and c['gap'] <= TOL_LACUNA_S)
            saida.append({
                'symbol': sym, 'epoch': m, 'open': float(c['o']),
                'high': float(c['h']), 'low': float(c['l']),
                'close': float(c['c']), 'tick_count': c['n'],
                'complete': 1 if completo else 0, 'revision': c['rev']})
        for k in [k for k in self._recentes if k[1] + GRAN_S + RETENCAO_S < ref_epoch]:
            del self._recentes[k]
        return saida


# -------------------------------------------------------------------- store

class Store:
    """Um sqlite, WAL. Escrita em lote (uma transacao por flush)."""

    def __init__(self, path):
        self.path = str(path)
        self.db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=NORMAL')
        for ddl in DDL:
            self.db.execute(ddl)
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('schema','universo-forex-60s-v1')")
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('mode',?)", (MODE,))
        self._ticks = []
        self._candles = []
        self.duplicados = 0

    def tick(self, symbol, epoch, quote, receipt):
        self._ticks.append((symbol, epoch, str(quote), receipt))

    def candle(self, c):
        self._candles.append((c['symbol'], GRAN_S, c['epoch'], c['open'],
                              c['high'], c['low'], c['close'], c['tick_count'],
                              c['complete'], c.get('revision', 0)))

    def evento(self, kind, detail=''):
        self.db.execute('INSERT INTO events(ts,kind,detail) VALUES(?,?,?)',
                        (time.time(), kind, str(detail)[:500]))

    def flush(self):
        if not self._ticks and not self._candles:
            return 0
        self.db.execute('BEGIN')
        try:
            for t in self._ticks:
                cur = self.db.execute(
                    'INSERT OR IGNORE INTO ticks VALUES(?,?,?,?)', t)
                if cur.rowcount == 0:
                    self.duplicados += 1
            for c in self._candles:
                self.db.execute(
                    'INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?,?,?)', c)
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
        n = len(self._ticks) + len(self._candles)
        self._ticks = []
        self._candles = []
        return n

    def close(self):
        try:
            self.flush()
        finally:
            self.db.close()


class LockEscritor:
    """Lock de kernel (um escritor por arquivo): fcntl no Linux, msvcrt no
    Windows. Nao deixa lock orfao: morre com o processo."""

    def __init__(self, path):
        self._path = str(path)
        self._f = None

    def __enter__(self):
        self._f = open(self._path, 'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                self._f.seek(0)
                msvcrt.locking(self._f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._f.close()
            raise Refused('LOCK_OCUPADO') from None
        return self

    def __exit__(self, *exc):
        if self._f is not None:
            self._f.close()
        return False


# ---------------------------------------------------------------- protocolo

def pedido_ticks(symbol, idx):
    return {'ticks': symbol, 'subscribe': 1, 'req_id': REQ_ID_BASE + idx}


def interpreta_frame(raw, pares):
    """Frame bruto -> ('tick', symbol, epoch, Decimal) | ('erro', symbol|None,
    codigo) | ('ignora',). Qualquer coisa fora do contrato = Refused."""
    if type(raw) is not str or not 0 < len(raw.encode('utf8')) <= MAX_BYTES:
        raise Refused('FRAME_BOUND')
    try:
        obj = json.loads(raw, parse_float=Decimal)
    except (ValueError, RecursionError):
        raise Refused('INVALID_JSON') from None
    if type(obj) is not dict:
        raise Refused('BROKER_ERROR_STOP')
    if obj.get('msg_type') == 'ping':
        return ('ignora',)
    rid = obj.get('req_id')
    idx = rid - REQ_ID_BASE if type(rid) is int else None
    sym = pares[idx] if idx is not None and 0 <= idx < len(pares) else None
    if 'error' in obj or 'errors' in obj:
        return ('erro', sym, _error_code(obj))
    if obj.get('msg_type') != 'tick':
        raise Refused('TICK_ENVELOPE')
    t = obj.get('tick')
    if type(t) is not dict or sym is None:
        raise Refused('TICK_FIELDS')
    ep, q = t.get('epoch'), t.get('quote')
    if t.get('symbol') != sym:
        raise Refused('TICK_CORRELATION')
    if type(ep) is not int or not 0 < ep < 2 ** 40:
        raise Refused('SYMBOL_EPOCH')
    try:
        dq = Decimal(q) if type(q) in (int, Decimal) else None
    except InvalidOperation:
        dq = None
    if dq is None or not dq.is_finite() or dq <= 0:
        raise Refused('QUOTE')
    return ('tick', sym, ep, dq)


def _sha(code):
    try:
        return hashlib.sha256(code.encode('ascii')).hexdigest()
    except UnicodeEncodeError:
        return ''


async def _conecta_real():
    from websockets.asyncio.client import connect

    class NoRedirect(connect):
        def process_redirect(self, exc):
            return exc
    return await NoRedirect(
        ENDPOINT, proxy=None, additional_headers=None, compression=None,
        ssl=ssl.create_default_context(), open_timeout=15, close_timeout=5,
        max_size=MAX_BYTES, max_queue=64, write_limit=16384,
        ping_interval=30, ping_timeout=10)


async def sessao(store, agg, pares, *, conecta=_conecta_real,
                 mono=time.monotonic, wall=time.time, sleep=asyncio.sleep,
                 intervalo_s=SUBSCRIBE_INTERVAL_S, deadline=None,
                 parar=lambda: False):
    """Uma sessao: conecta, assina 1 par a cada intervalo_s, grava ticks e
    candles fechados. Devolve 'FIM' (deadline/parar) ou 'MERCADO_FECHADO'
    (todas as assinaturas recusadas por mercado fechado)."""
    if len(pares) > MAX_ASSINATURAS_POR_CONEXAO:
        raise Refused('ASSINATURAS_ACIMA_DO_TETO')
    ws = await conecta()
    fechados = set()
    enviados = 0
    proximo = mono()
    ultimo_tick = mono()
    try:
        while True:
            agora = mono()
            if parar() or (deadline is not None and agora >= deadline):
                return 'FIM'
            if enviados < len(pares) and agora >= proximo:
                await asyncio.wait_for(
                    ws.send(json.dumps(pedido_ticks(pares[enviados], enviados))), 10)
                enviados += 1
                proximo = agora + intervalo_s
            try:
                raw = await asyncio.wait_for(ws.recv(), 1)
            except asyncio.TimeoutError:
                raw = None
            except Exception:
                raise TransportLost('RECV') from None
            if raw is not None:
                r = interpreta_frame(raw, pares)
                if r[0] == 'tick':
                    _, sym, ep, q = r
                    store.tick(sym, ep, q, wall())
                    agg.tick(sym, ep, q)
                    ultimo_tick = mono()
                elif r[0] == 'erro':
                    code = r[2]
                    if _sha(code) == MARKET_CLOSED_REFUSAL_SHA256 and r[1]:
                        fechados.add(r[1])
                        store.evento('PAR_MERCADO_FECHADO', r[1])
                        if len(fechados) == len(pares):
                            return 'MERCADO_FECHADO'
                    else:
                        raise SessionRefused(code)
            for c in agg.fecha_ate(agg.max_epoch):
                store.candle(c)
            store.flush()
            if mono() - ultimo_tick > IDLE_S and enviados == len(pares):
                raise TransportLost('TICK_IDLE')
            if raw is None:
                await sleep(0)
    finally:
        for c in agg.fecha_ate(int(wall())):
            store.candle(c)
        try:
            store.flush()
        finally:
            close = getattr(ws, 'close', None)
            if close is not None:
                try:
                    await asyncio.wait_for(close(), 10)
                except BaseException:
                    store.evento('WS_CLOSE_FALHOU')


async def roda(store, pares, ladder, *, conecta=_conecta_real,
               mono=time.monotonic, wall=time.time, sleep=asyncio.sleep,
               intervalo_s=SUBSCRIBE_INTERVAL_S, deadline=None,
               parar=lambda: False):
    """Laco do coletor com a escada de recusas. Devolve o status final."""
    agg = Agregador60()
    falhas = 0
    while not parar() and (deadline is None or mono() < deadline):
        try:
            res = await sessao(store, agg, pares, conecta=conecta, mono=mono,
                               wall=wall, sleep=sleep, intervalo_s=intervalo_s,
                               deadline=deadline, parar=parar)
            falhas = 0
            if res == 'FIM':
                return 'FIM'
            espera = ladder.record_market_closed(int(wall()))
            store.evento('MERCADO_FECHADO', espera)
            if espera < 0:
                raise Refused('SESSION_REFUSAL_LATCH')
            await sleep(espera)
        except TransportLost:
            falhas += 1
            store.evento('TRANSPORT_GAP', falhas)
            if falhas >= MAX_FALHAS_SEGUIDAS:
                raise Refused('RECONNECT_CAP') from None
            await sleep(DELAYS_RECONEXAO_S[min(falhas, len(DELAYS_RECONEXAO_S)) - 1])
        except SessionRefused as exc:
            code = exc.args[0] if exc.args and type(exc.args[0]) is str else 'UNSPECIFIED'
            agora = int(wall())
            if code in TRANSIENT_CODES:
                espera = ladder.record(agora)
            else:
                espera = ladder.latch_now(agora)
            store.evento('SESSION_REFUSAL', 'sha=' + _sha(code)[:16])
            if espera < 0:
                raise Refused('SESSION_REFUSAL_LATCH') from None
            await sleep(espera)
    return 'FIM'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description='Coletor publico do universo forex (so dados, nunca ordens)')
    ap.add_argument('--root', default=os.environ.get('ODT_COLETA_ROOT'))
    ap.add_argument('--hours', type=int, default=8)
    a = ap.parse_args(argv)
    if not ligado():
        print(json.dumps({'event': 'COLETA_UNIVERSO_OFF', 'flag': FLAG}))
        return 2
    if not a.root:
        print(json.dumps({'event': 'ROOT_OBRIGATORIO'}))
        return 2
    state = Path(a.root) / 'state'
    state.mkdir(parents=True, exist_ok=True)
    pares = lista_de_pares()
    with LockEscritor(state / (DB_NOME + '.lock')):
        store = Store(state / DB_NOME)
        ladder = RefusalLadder(str(state / (DB_NOME + '.refusals.json')))
        deadline = time.monotonic() + a.hours * 3600
        try:
            st = asyncio.run(roda(store, pares, ladder, deadline=deadline))
        except Refused as exc:
            store.evento('PARADO', exc.args[0] if exc.args else 'REFUSED')
            print(json.dumps({'event': 'COLETA_UNIVERSO_PARADA',
                              'code': exc.args[0] if exc.args else 'REFUSED'}))
            return 3
        finally:
            store.close()
    print(json.dumps({'event': 'COLETA_UNIVERSO_FIM', 'status': st}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
