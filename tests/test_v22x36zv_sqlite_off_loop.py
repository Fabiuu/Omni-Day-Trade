"""v22x36zv (decisão registrada): persistencia de candles FORA do event
loop (to_thread, conexao dedicada WAL + busy_timeout curto + transacao
unica por passada) e pragmas da conexao principal. Criterio do dono:
lag do event loop < 0,5s com o DB travado por outro processo."""
import asyncio
import multiprocessing as mp
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.aceite_1_live_demo import (_aplica_pragmas_conn_runner,
                                        _candles_persiste_loop,
                                        _persiste_candles_off_thread)

SCHEMA = Path('engine/storage/schema.sql')


def _m1(symbol, epoch, o, h, l, c):
    return SimpleNamespace(symbol=symbol, granularity_s=60, epoch=epoch,
                           open=o, high=h, low=l, close=c)


def _feed(closed):
    return SimpleNamespace(batch=SimpleNamespace(closed=tuple(closed)))


def _cria_db(path):
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA.read_text(encoding='utf-8'))
    conn.commit()
    conn.close()


def _segura_lock(db_path, pronto, solta):
    """Processo FILHO: segura um BEGIN EXCLUSIVE no DB ate `solta`."""
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.execute('PRAGMA busy_timeout=0')
    conn.execute('BEGIN EXCLUSIVE')
    conn.execute(
        "INSERT OR REPLACE INTO candles (symbol, granularity_s, epoch,"
        " open, high, low, close) VALUES ('LOCK', 60, 1, 1, 1, 1, 1)")
    pronto.set()
    while not solta.wait(0.05):
        pass
    conn.rollback()
    conn.close()


def test_pragmas_conn_runner_wal_e_busy_timeout(tmp_path):
    db = tmp_path / 'run.sqlite'
    _cria_db(db)
    conn = sqlite3.connect(str(db), isolation_level=None)
    _aplica_pragmas_conn_runner(conn)
    assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
    assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 250
    conn.close()


def test_off_thread_transacao_unica(tmp_path, monkeypatch):
    db = tmp_path / 'run.sqlite'
    _cria_db(db)
    base = 1_700_000_000 - (1_700_000_000 % 900)
    feeds = {}
    for i in range(3):
        sym = 'frxSYM%d' % i
        feeds[sym] = _feed([_m1(sym, base + 60 * j, 1.0, 2.0, 0.5, 1.5)
                            for j in range(20)])
    commits = {'n': 0}
    real_connect = sqlite3.connect

    class ContaCommit:
        def __init__(self, *a, **k):
            self._c = real_connect(*a, **k)

        def __getattr__(self, nome):
            return getattr(self._c, nome)

        def commit(self):
            commits['n'] += 1
            return self._c.commit()

        def close(self):
            return self._c.close()

    monkeypatch.setattr(sqlite3, 'connect', ContaCommit)
    n = _persiste_candles_off_thread(feeds, str(db))
    assert n == 3 * (20 + 2)
    assert commits['n'] == 1
    ver = real_connect(str(db))
    assert ver.execute(
        'SELECT count(*) FROM candles WHERE granularity_s=60'
        ).fetchone()[0] == 3 * 20
    ver.close()


def test_off_thread_sem_candles_retorna_zero(tmp_path):
    db = tmp_path / 'run.sqlite'
    _cria_db(db)
    feeds = {'frxEURUSD': SimpleNamespace(batch=None)}
    assert _persiste_candles_off_thread(feeds, str(db)) == 0


def test_off_thread_falha_nunca_levanta(tmp_path):
    feeds = {'frxEURUSD': _feed([_m1('frxEURUSD', 1700000000,
                                     1.0, 2.0, 0.5, 1.5)])}
    assert _persiste_candles_off_thread(
        feeds, str(tmp_path / 'nao-existe' / 'run.sqlite')) is None


def test_lag_loop_com_db_travado_por_outro_processo(tmp_path):
    """Criteridecisão registrada: com o DB em BEGIN EXCLUSIVE de OUTRO
    processo, o loop de persistencia (to_thread) falha rapido e o
    lag do event loop fica < 0,5s."""
    db = tmp_path / 'run.sqlite'
    _cria_db(db)
    ctx = mp.get_context('spawn')
    pronto = ctx.Event()
    solta = ctx.Event()
    filho = ctx.Process(target=_segura_lock, args=(str(db), pronto, solta))
    filho.start()
    assert pronto.wait(30)
    base = 1_700_000_000 - (1_700_000_000 % 900)
    feeds = {'frxEURUSD': _feed([_m1('frxEURUSD', base + 60 * j,
                                     1.0, 2.0, 0.5, 1.5)
                                 for j in range(20)])}
    lags = []

    async def monitor(parar):
        t0 = time.monotonic()
        while not parar['fim']:
            await asyncio.sleep(0.05)
            agora = time.monotonic()
            lags.append(agora - t0 - 0.05)
            t0 = agora

    async def principal():
        parar = {'fim': False}
        mon = asyncio.ensure_future(monitor(parar))
        stop = {'stop': False}
        chamadas = {'n': 0}

        async def dormir(_s):
            chamadas['n'] += 1
            if chamadas['n'] >= 2:
                stop['stop'] = True

        await _candles_persiste_loop(feeds, None, stop,
                                     intervalo_s=0.05, dormir=dormir,
                                     db_path=str(db),
                                     busy_timeout_ms=250)
        parar['fim'] = True
        await mon

    try:
        asyncio.run(asyncio.wait_for(principal(), timeout=30))
    finally:
        solta.set()
        filho.join(15)
        if filho.is_alive():
            filho.terminate()
    max_lag = max(lags) if lags else 0.0
    assert max_lag < 0.5
    # lock exclusivo segurou a escrita: nada do runner foi gravado
    ver = sqlite3.connect(str(db))
    assert ver.execute(
        "SELECT count(*) FROM candles WHERE symbol != 'LOCK'"
        ).fetchone()[0] == 0
    ver.close()
