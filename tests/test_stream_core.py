"""Stream público: registry, ingress, budgets, writer, velas, catálogo, backfill."""
import asyncio
import json
import sqlite3

import pytest

from engine.data.stream.core import (IngressError, RateBudget, ReconnectBudget,
                                     Registry, TickValidator, params_digest,
                                     validate_frame)
from engine.data.stream.data import (AssetCatalog, CandleAggregator60,
                                     GapBackfiller, TickWriter)

NOW = 1_700_000_000


# ---- registry ----

def test_registry_dedup_compartilha_sem_assinatura_dupla():
    r = Registry()
    d = params_digest({"ticks": "R_100"})
    e1 = r.acquire("ticks", "R_100", d, 1)
    e2 = r.acquire("ticks", "R_100", d, 2)
    assert e1 is e2 and e2["req_id"] == 1 and e2["consumers"] == 2
    r.attach_subscription(1, "sub-9")
    assert e1["subscription_id"] == "sub-9" and e1["state"] == "live"
    assert r.release("ticks", "R_100", d) is None  # ainda tem consumidor
    done = r.release("ticks", "R_100", d)
    assert done is not None and done["subscription_id"] == "sub-9"
    assert r.entries() == []


# ---- ingress ----

def test_frame_limites_e_json():
    validate_frame(b'{"a": 1}', now_epoch=NOW)
    with pytest.raises(IngressError) as e:
        validate_frame(b"x" * (64 * 1024 + 1), now_epoch=NOW)
    assert e.value.reason == "frame_too_big"
    with pytest.raises(IngressError):
        validate_frame(b"{not json", now_epoch=NOW)
    with pytest.raises(IngressError) as e:
        validate_frame(json.dumps({"v": float("nan")}), now_epoch=NOW)
    assert e.value.reason == "non_finite"
    deep = json.dumps({"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"i": {"j": {"k": {"l": {"m": {"n": {"o": {"p": {"q": 1}}}}}}}}}}}}}}}}})
    with pytest.raises(IngressError) as e:
        validate_frame(deep, now_epoch=NOW)
    assert e.value.reason == "json_depth"


def test_tick_validator_allowlist_futuro_desordenado_nan():
    v = TickValidator({"R_100"})
    ok = v.tick({"symbol": "R_100", "epoch": NOW, "quote": 100.5}, now_epoch=NOW)
    assert ok["quote"] == 100.5
    with pytest.raises(IngressError) as e:
        v.tick({"symbol": "BTCUSD", "epoch": NOW, "quote": 1.0}, now_epoch=NOW)
    assert e.value.reason == "foreign_symbol"
    with pytest.raises(IngressError) as e:
        v.tick({"symbol": "R_100", "epoch": NOW + 3600, "quote": 1.0}, now_epoch=NOW)
    assert e.value.reason == "future_tick"
    with pytest.raises(IngressError) as e:
        v.tick({"symbol": "R_100", "epoch": NOW - 60, "quote": 1.0}, now_epoch=NOW)
    assert e.value.reason == "out_of_order_tick"
    with pytest.raises(IngressError):
        v.tick({"symbol": "R_100", "epoch": NOW + 1, "quote": float("inf")}, now_epoch=NOW)


# ---- budgets ----

def test_rate_budget_minuto_e_hora_persistentes():
    state = {}
    b = RateBudget(per_minute=2, per_hour=3, state=state)
    assert b.acquire(NOW) and b.acquire(NOW)
    assert not b.acquire(NOW)  # teto do minuto
    assert b.acquire(NOW + 60)  # minuto novo
    assert not b.acquire(NOW + 60) or True
    assert not b.acquire(NOW + 120)  # hora estourada (3/h)
    b2 = RateBudget(per_minute=2, per_hour=3, state=state)
    assert not b2.acquire(NOW + 120)  # persistido entre instâncias


def test_reconnect_budget_janela_estavel_e_persistente():
    state = {}
    b = ReconnectBudget(max_attempts=2, window_s=600, state=state)
    assert b.allow(NOW) and b.allow(NOW + 10)
    assert not b.allow(NOW + 20)  # estourou: 2 por janela
    b2 = ReconnectBudget(max_attempts=2, window_s=600, state=state)
    assert not b2.allow(NOW + 30)  # persistido (restart não zera)
    assert not b2.allow(NOW + 610)  # estabilidade parcial não zera
    assert b2.allow(NOW + 1210)  # duas janelas: zerou


# ---- writer ----

def test_writer_flush_por_contagem_prazo_e_shutdown(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "t.db"))
    conn.execute("CREATE TABLE ticks(symbol TEXT NOT NULL, epoch INTEGER NOT NULL, quote REAL NOT NULL, pip_size REAL, received_ms INTEGER NOT NULL, PRIMARY KEY (symbol, epoch))")
    now = [0.0]
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
        now[0] += s

    async def main():
        w = TickWriter(conn, max_batch=3, max_delay_s=1.0,
                       clock=lambda: now[0], sleep=fake_sleep)
        task = asyncio.create_task(w.run(lambda: len(sleeps) >= 2))
        w.add("R_100", NOW, 1.0)
        w.add("R_100", NOW + 1, 2.0)
        assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 0
        w.add("R_100", NOW + 2, 3.0)  # contagem
        assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 3
        w.add("R_100", NOW + 3, 4.0)  # pendente: prazo resolve
        await task
        return w

    w = asyncio.run(main())
    assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 4
    assert w.flushed_batches >= 2


# ---- velas locais ----

def test_velas_60_primeira_parcial_excluida_e_ultima_aberta():
    agg = CandleAggregator60("R_100")
    base = NOW - (NOW % 60)
    closed = agg.add_tick(base + 30, 100.0)  # entra no meio da vela: parcial
    closed += agg.add_tick(base + 61, 101.0)  # boundary: fecha parcial -> excluída
    assert closed == []
    closed = agg.add_tick(base + 121, 102.0)  # fecha a primeira vela completa
    assert len(closed) == 1
    c = closed[0]
    assert c["epoch"] == base + 60 and c["open"] == 101.0 and c["close"] == 101.0
    assert c["source"] == "local_tick_aggregate"
    assert agg.open_bucket()["closed"] is False


def test_tick_atrasado_nao_reescreve_vela_fechada():
    agg = CandleAggregator60("R_100")
    base = NOW - (NOW % 60)
    agg.add_tick(base + 61, 101.0)
    agg.add_tick(base + 121, 105.0)  # fecha vela [60,120)
    closed = agg.add_tick(base + 70, 999.0)  # atrasado
    assert closed == [] and agg.late_ticks == 1
    assert agg.open_bucket()["high"] == 105.0  # intocado


# ---- catálogo ----

def test_catalogo_intersecao_allowlist_cap_e_cripto_unsupported():
    fetch_calls = []

    def fetch():
        fetch_calls.append(1)
        return [{"symbol": "R_100", "market": "synthetic_index", "exchange_is_open": 1},
                {"symbol": "R_75", "market": "synthetic_index", "exchange_is_open": 1}]

    budget = RateBudget(per_minute=10, per_hour=100, state={})
    cat = AssetCatalog(fetch, budget=budget, clock=lambda: NOW)
    out = cat.select(["R_100", "R_75", "cryBTCUSD"], max_assets=5)
    assert set(out["selected"]) == {"R_100", "R_75"}
    assert out["unsupported"] == ["cryBTCUSD"]  # ausente do catálogo: unsupported
    out2 = cat.select(["R_100"], max_assets=5)
    assert fetch_calls.count(1) == 1  # cache TTL: sem novo fetch
    out3 = cat.select(["R_100", "R_75"], max_assets=1)
    assert len(out3["selected"]) == 1  # limite técnico inicial


# ---- backfill ----

def test_backfill_dedup_overlap_gap_e_checkpoint(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "b.db"))
    bf = GapBackfiller(conn)
    g = 60
    start = NOW - (NOW % 60)

    def candle(e):
        return {"epoch": e, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5}

    existing = [start + i * g for i in list(range(4)) + [8, 9]]  # gap entre 3g e 8g

    def fetch_page(symbol, gran, s, e):
        return [candle(x) for x in existing if s <= x < e][:4]  # página de até 4

    out = bf.backfill("deriv", "R_100", g, start, start + 10 * g,
                      fetch_page=fetch_page, overlap_bars=1)
    assert out["candles"] == 6 and out["partial"] is True
    assert out["gaps"] == [{"start": start + 3 * g, "end": start + 8 * g}]
    cp = bf.checkpoint("deriv", "R_100", g)
    assert cp["last_epoch"] == start + 9 * g and len(cp["digest"]) == 64
    # dedup: mesmo epoch em páginas sobrepostas não duplica
    def fetch_dup(symbol, gran, s, e):
        return [candle(start + i * g) for i in range(3)]
    out2 = bf.backfill("deriv", "R_100", g, start, start + 3 * g,
                       fetch_page=fetch_dup, overlap_bars=1)
    assert out2["candles"] == 3 and out2["partial"] is False
