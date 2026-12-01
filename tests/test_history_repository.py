"""Repositório histórico read-only + agregação determinística (contract120)."""
import sqlite3

import pytest

from engine.data.history_repository import (ALLOWED_GRANULARITIES,
                                            MAX_BARS_PER_PAGE, aggregate_bars,
                                            fetch_page, heikin_ashi, manifest)

T0 = 1_700_000_000 - (1_700_000_000 % 60)  # alinhado a 60


def base_rows(n, start=T0):
    return [(start + i * 60, 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i)
            for i in range(n)]


def mkconn(n=40):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE candles(symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    conn.executemany("INSERT INTO candles VALUES ('R_100', 60, ?, ?, ?, ?, ?)",
                     base_rows(n))
    return conn


def test_allowlist_rejeita_bool_float_string_e_fora_da_lista():
    for bad in (True, 60.0, "60", 61, 0, -60, 7200, None):
        with pytest.raises(ValueError):
            aggregate_bars([], bad, T0 + 3600)
    for ok in ALLOWED_GRANULARITIES:
        aggregate_bars([], ok, T0 + 10 * ok)


def test_agregacao_120_ohlc_e_alinhamento_utc():
    start = T0 - (T0 % 120)  # alinhado a 120
    bars, un = aggregate_bars(base_rows(4, start), 120, start + 240)
    assert un == []
    assert len(bars) == 2
    b = bars[0]
    assert b["epoch"] == start and b["epoch"] % 120 == 0  # bucket ancorado no epoch 0
    assert b["closed_at"] == b["epoch"] + 120
    assert b["volume"] is None  # nunca zero inventado
    assert b["open"] == 100.0 and b["close"] == 101.5
    assert b["high"] == 102.0 and b["low"] == 99.0
    assert all(x["high"] >= x["open"] >= x["low"] for x in bars)
    assert all(x["high"] >= x["close"] >= x["low"] for x in bars)


def test_primeiro_open_ultimo_close_max_min():
    start = T0 - (T0 % 120)
    rows = [(start, 10.0, 12.0, 9.0, 11.0), (start + 60, 11.0, 15.0, 8.0, 14.0)]
    bars, _ = aggregate_bars(rows, 120, start + 120)
    assert len(bars) == 1
    assert bars[0]["open"] == 10.0 and bars[0]["close"] == 14.0
    assert bars[0]["high"] == 15.0 and bars[0]["low"] == 8.0


def test_bucket_incompleto_gap_e_duplicata_sao_indisponiveis():
    start = T0 - (T0 % 120)
    incompleto = [(start, 10.0, 11.0, 9.0, 10.5)]
    bars, un = aggregate_bars(incompleto, 120, start + 120)
    assert bars == [] and len(un) == 1 and un[0]["reason"] == "gap_or_duplicate"
    duplicado = [(start, 10.0, 11.0, 9.0, 10.5)] * 2 + [(start + 60, 11.0, 12.0, 10.0, 11.5)]
    bars, un = aggregate_bars(duplicado, 120, start + 120)
    assert bars == [] and len(un) == 1


def test_vela_em_formacao_nunca_entra():
    start = T0 - (T0 % 120)
    rows = [(start, 10.0, 11.0, 9.0, 10.5), (start + 60, 11.0, 12.0, 10.0, 11.5)]
    bars, _ = aggregate_bars(rows, 120, start + 119)  # cutoff antes do fechamento
    assert bars == []
    bars, _ = aggregate_bars(rows, 120, start + 120)
    assert len(bars) == 1


def test_linha_suja_nan_e_ignorada_e_bucket_fica_indisponivel():
    start = T0 - (T0 % 120)
    rows = [(start, 10.0, 11.0, 9.0, 10.5), (start + 60, float("nan"), 12.0, 10.0, 11.5)]
    bars, un = aggregate_bars(rows, 120, start + 120)
    assert bars == [] and len(un) == 1


def test_heikin_ashi_deterministico_derivado_e_marcado():
    bars, _ = aggregate_bars(base_rows(6), 120, T0 + 360)
    ha1 = heikin_ashi(bars)
    ha2 = heikin_ashi(bars)
    assert ha1 == ha2  # mesma janela+seed, mesmo resultado
    assert all(b["derived"] is True and b["algorithm"] == "heikin_ashi_v1" for b in ha1)
    assert all("seed_epoch" in b for b in ha1)
    # HA close = média OHLC do bar original
    b0 = bars[0]
    assert abs(ha1[0]["close"] - (b0["open"] + b0["high"] + b0["low"] + b0["close"]) / 4) < 1e-9


def test_manifesto_cobertura_gaps_e_digest():
    conn = mkconn(10)
    conn.execute("DELETE FROM candles WHERE epoch=?", (T0 + 5 * 60,))  # lacuna
    m = manifest(conn, "R_100")
    assert m["bars"] == 9 and m["base_granularity_s"] == 60
    assert m["start_epoch"] == T0 and m["end_epoch"] == T0 + 600
    assert m["gaps"] == [{"start": T0 + 4 * 60, "end": T0 + 6 * 60}]
    assert len(m["digest_sha256"]) == 64
    assert manifest(mkconn(10), "R_75")["bars"] == 0  # símbolo sem dado: cobertura vazia


def test_paginacao_cursor_limites_e_missing():
    conn = mkconn(20)
    p1 = fetch_page(conn, "R_100", 60, T0, T0 + 1200, cutoff_epoch=T0 + 1200, limit=5)
    assert p1["bar_count"] == 5 and p1["next_cursor"] is not None
    p2 = fetch_page(conn, "R_100", 60, T0, T0 + 1200, cutoff_epoch=T0 + 1200,
                    cursor=p1["next_cursor"], limit=5)
    assert p2["bars"][0]["epoch"] > p1["bars"][-1]["epoch"]
    assert p2["limits"]["max_bars_per_page"] == MAX_BARS_PER_PAGE
    with pytest.raises(ValueError):
        fetch_page(conn, "R_100", 60, T0 + 1200, T0, cutoff_epoch=T0 + 1200)
    with pytest.raises(ValueError):
        fetch_page(conn, "R_100", 60, T0, T0 + 1200, cutoff_epoch=T0 + 1200, limit=99999)


def test_agregado_via_fetch_page_marca_parcial_com_gap():
    conn = mkconn(10)
    conn.execute("DELETE FROM candles WHERE epoch=?", (T0 + 2 * 60,))
    p = fetch_page(conn, "R_100", 300, T0, T0 + 600, cutoff_epoch=T0 + 600)
    assert p["partial_history"] is True
    assert p["missing"]  # bucket com gap reportado, nunca preenchido


def test_paginacao_g120_nao_perde_bucket():
    """Repro dev A: 6 barras 0..300, g120, limit 1 -> 3 páginas completas,
    next_cursor correto, nenhum bucket perdido nem fim fingido."""
    import sqlite3
    from engine.data.history_repository import fetch_page
    conn = sqlite3.connect(':memory:')
    conn.execute("CREATE TABLE candles(symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    for e in range(0, 360, 60):
        conn.execute("INSERT INTO candles VALUES('R_100',60,?,?,?,?,?)",
                     (e, 1, 2, 0.5, 1.5))
    got, cursor = [], None
    for _ in range(5):
        page = fetch_page(conn, 'R_100', 120, 0, 360, cutoff_epoch=360,
                          cursor=cursor, limit=1)
        got += [b['epoch'] for b in page['bars']]
        cursor = page['next_cursor']
        if cursor is None:
            break
    assert got == [0, 120, 240]
    assert cursor is None  # fim real, depois do último bucket


def test_paginacao_gap_nao_perde_bucket_nem_finge_fim():
    """Repro dev A: epochs [0,120,180,240,300,360,420] (gap em 60), g120,
    limit 1 -> páginas [120],[240],[360]; bucket cortado é relido inteiro."""
    import sqlite3
    from engine.data.history_repository import fetch_page
    conn = sqlite3.connect(':memory:')
    conn.execute("CREATE TABLE candles(symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    for e in [0, 120, 180, 240, 300, 360, 420]:
        conn.execute("INSERT INTO candles VALUES('R_100',60,?,?,?,?,?)",
                     (e, 1, 2, 0.5, 1.5))
    got, cursor = [], None
    for _ in range(8):
        page = fetch_page(conn, 'R_100', 120, 0, 480, cutoff_epoch=480,
                          cursor=cursor, limit=1)
        got += [b['epoch'] for b in page['bars']]
        cursor = page['next_cursor']
        if cursor is None:
            break
    assert got == [120, 240, 360]
    assert cursor is None
