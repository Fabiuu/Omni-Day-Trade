"""v22x36b (decisão registrada): persistencia de candles REAIS do feed no
run.sqlite (M1 + agregado M15) para o state.json do launcher. Aditivo:
falha NUNCA levanta."""
import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.aceite_1_live_demo import (_agrega_m15,
                                        _candles_persiste_loop,
                                        _persiste_candles_feeds)

SCHEMA = Path('engine/storage/schema.sql')


def _m1(symbol, epoch, o, h, l, c):
    return SimpleNamespace(symbol=symbol, granularity_s=60, epoch=epoch,
                           open=o, high=h, low=l, close=c)


def _feed(symbol, closed):
    return SimpleNamespace(batch=SimpleNamespace(closed=tuple(closed)))


def _conn(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'run.sqlite'),
                           isolation_level=None)
    conn.executescript(SCHEMA.read_text(encoding='utf-8'))
    return conn


def test_agrega_m15_ohlc_correto():
    base = 1_700_000_000 - (1_700_000_000 % 900)
    m1 = [_m1('frxEURUSD', base + 60 * i, 1.0 + i, 1.5 + i, 0.5 + i,
              1.1 + i) for i in range(15)]
    out = _agrega_m15(m1)
    assert len(out) == 1
    g = out[0]
    assert g['epoch'] == base
    assert g['open'] == pytest.approx(1.0)
    assert g['high'] == pytest.approx(15.5)
    assert g['low'] == pytest.approx(0.5)
    assert g['close'] == pytest.approx(15.1)


def test_agrega_m15_grupo_parcial_e_real():
    base = 1_700_000_000 - (1_700_000_000 % 900)
    m1 = [_m1('frxEURUSD', base + 60 * i, 2.0, 3.0, 1.0, 2.5)
          for i in range(4)]
    out = _agrega_m15(m1)
    assert len(out) == 1
    assert out[0]['close'] == pytest.approx(2.5)


def test_persiste_m1_e_m15_no_db(tmp_path):
    base = 1_700_000_000 - (1_700_000_000 % 900)
    m1 = [_m1('frxEURUSD', base + 60 * i, 1.0, 2.0, 0.5, 1.5)
          for i in range(20)]
    feeds = {'frxEURUSD': _feed('frxEURUSD', m1)}
    conn = _conn(tmp_path)
    n = _persiste_candles_feeds(feeds, conn)
    assert n == 20 + 2  # 20 M1 + 2 grupos M15
    rows60 = conn.execute(
        'SELECT count(*) FROM candles WHERE granularity_s=60').fetchone()
    rows900 = conn.execute(
        'SELECT epoch,open,high,low,close FROM candles'
        ' WHERE granularity_s=900 ORDER BY epoch').fetchall()
    assert rows60[0] == 20
    assert len(rows900) == 2
    assert rows900[0][0] == base
    # idempotente: rodar de novo nao duplica nem falha
    n2 = _persiste_candles_feeds(feeds, conn)
    assert n2 == n
    assert conn.execute(
        'SELECT count(*) FROM candles WHERE granularity_s=60'
        ).fetchone()[0] == 20


def test_persiste_sem_batch_nao_falha(tmp_path):
    feeds = {'frxEURUSD': SimpleNamespace(batch=None)}
    conn = _conn(tmp_path)
    assert _persiste_candles_feeds(feeds, conn) == 0


def test_persiste_falha_nunca_levanta(tmp_path):
    class ConnRuim:
        def execute(self, *a, **k):
            raise sqlite3.OperationalError('db travado')

        def executemany(self, *a, **k):
            raise sqlite3.OperationalError('db travado')

        def commit(self):
            raise sqlite3.OperationalError('db travado')

    base = 1_700_000_000 - (1_700_000_000 % 900)
    m1 = [_m1('frxEURUSD', base, 1.0, 2.0, 0.5, 1.5)]
    feeds = {'frxEURUSD': _feed('frxEURUSD', m1)}
    assert _persiste_candles_feeds(feeds, ConnRuim()) is None


def test_loop_para_com_stop_flag(tmp_path):
    base = 1_700_000_000 - (1_700_000_000 % 900)
    m1 = [_m1('frxEURUSD', base, 1.0, 2.0, 0.5, 1.5)]
    feeds = {'frxEURUSD': _feed('frxEURUSD', m1)}
    conn = _conn(tmp_path)
    stop = {'stop': True}

    async def dormir(_s):
        return None

    asyncio.run(_candles_persiste_loop(feeds, conn, stop, dormir=dormir))
    assert conn.execute(
        'SELECT count(*) FROM candles WHERE granularity_s=60'
        ).fetchone()[0] == 1


def test_loop_repete_ate_stop(tmp_path):
    base = 1_700_000_000 - (1_700_000_000 % 900)
    m1 = [_m1('frxEURUSD', base, 1.0, 2.0, 0.5, 1.5)]
    feeds = {'frxEURUSD': _feed('frxEURUSD', m1)}
    conn = _conn(tmp_path)
    stop = {'stop': False}
    chamadas = {'n': 0}

    async def dormir(_s):
        chamadas['n'] += 1
        if chamadas['n'] >= 2:
            stop['stop'] = True

    asyncio.run(_candles_persiste_loop(feeds, conn, stop, dormir=dormir))
    assert chamadas['n'] == 2
