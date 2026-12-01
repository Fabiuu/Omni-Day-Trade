"""Recibo de scan por par (ensaio caçador fase 0). Offline, sem rede."""
import json
import sqlite3

import pytest

from engine.signals.hunter import (
    HUNTER_HISTORY_BARS,
    HUNTER_RECEIPT_KIND,
    record_hunter_receipt,
    run_hunter_cycle_with_receipts,
)

T0 = 1_700_000_100  # alinhado a buckets UTC de 900
G = 900
SYMBOL = "frxEURUSD"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.isolation_level = None
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
                 " open REAL, high REAL, low REAL, close REAL)")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    return conn


def _bucket(conn, symbol, i, o=1.0, h=1.0, l=1.0, c=1.0):
    base = T0 + i * G
    for j in range(15):
        conn.execute("INSERT INTO candles VALUES (?,?,?,?,?,?,?)",
                     (symbol, 60, base + j * 60, o, h, l, c))


def _fill(conn, symbol, start, end):
    """Buckets [start, end) completos e flat."""
    for i in range(start, end):
        _bucket(conn, symbol, i)


def _receipts(conn, session="s1", cutoff=None, **kw):
    cutoff = cutoff if cutoff is not None else T0 + 250 * G
    run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=cutoff,
                                   session_id=session, **kw)
    rows = conn.execute(
        "SELECT payload FROM journal WHERE kind=? ORDER BY payload",
        (HUNTER_RECEIPT_KIND,)).fetchall()
    return {json.loads(r[0])["symbol"]: json.loads(r[0]) for r in rows}


def test_49_barras_sem_dados_e_50_escaneia():
    conn = _conn()
    _fill(conn, SYMBOL, 0, 49)
    r = _receipts(conn)[SYMBOL]
    assert r["result"] == "sem_dados" and r["bars900_usadas"] == 49
    assert r["observado_em"] is None and r["cobertura_ok"] is False
    conn = _conn()
    _fill(conn, SYMBOL, 0, 50)
    r = _receipts(conn)[SYMBOL]
    assert r["result"] == "sem_padrao" and r["bars900_usadas"] == 50
    assert r["observado_em"] == T0 + 49 * G and r["cobertura_ok"] is False


def test_199_e_200_barras_cobertura():
    conn = _conn()
    _fill(conn, SYMBOL, 0, 199)
    assert _receipts(conn)[SYMBOL]["cobertura_ok"] is False
    conn = _conn()
    _fill(conn, SYMBOL, 0, 200)
    r = _receipts(conn)[SYMBOL]
    assert r["cobertura_ok"] is True and r["bars900_usadas"] == HUNTER_HISTORY_BARS


def test_gap_interno_vs_borda_incompleta():
    # gap interno: faltam buckets 100..109 no meio
    conn = _conn()
    _fill(conn, SYMBOL, 0, 100)
    _fill(conn, SYMBOL, 110, 250)
    r = _receipts(conn)[SYMBOL]
    assert r["result"] == "gap"
    assert r["observado_em"] == T0 + 249 * G  # último bucket usado, nunca 0
    # borda incompleta: faltam os ÚLTIMOS 5 buckets -> não é gap
    conn = _conn()
    _fill(conn, SYMBOL, 0, 245)
    r = _receipts(conn)[SYMBOL]
    assert r["result"] == "sem_padrao"
    assert r["observado_em"] == T0 + 244 * G


def test_cutoff_exato_bucket_fechado_entra_aberto_nao():
    conn = _conn()
    _fill(conn, SYMBOL, 0, 101)
    # bucket 100 fecha EXATAMENTE no cutoff: incluído
    r = _receipts(conn, cutoff=T0 + 101 * G)[SYMBOL]
    assert r["observado_em"] == T0 + 100 * G
    # 1s antes: bucket 100 ainda aberto, último fechado é 99
    conn2 = _conn()
    _fill(conn2, SYMBOL, 0, 101)
    r = _receipts(conn2, cutoff=T0 + 101 * G - 1)[SYMBOL]
    assert r["observado_em"] == T0 + 99 * G


def test_velas_futuras_nunca_ancoram():
    conn = _conn()
    _fill(conn, SYMBOL, 300, 500)  # tudo no futuro do cutoff
    r = _receipts(conn)[SYMBOL]
    assert r["result"] == "sem_dados" and r["observado_em"] is None


def test_repeticao_mesma_sessao_cutoff_nao_duplica():
    conn = _conn()
    _fill(conn, SYMBOL, 0, 60)
    cutoff = T0 + 250 * G
    n1 = run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=cutoff,
                                        session_id="s1")
    n2 = run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=cutoff,
                                        session_id="s1")
    assert n1 == 25 and n2 == 0
    assert conn.execute("SELECT COUNT(*) FROM journal WHERE kind=?",
                        (HUNTER_RECEIPT_KIND,)).fetchone()[0] == 25
    # outra sessão no mesmo cutoff grava normalmente
    n3 = run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=cutoff,
                                        session_id="s2")
    assert n3 == 25


def test_skip_symbols_recibo_skipped():
    conn = _conn()
    _fill(conn, SYMBOL, 0, 60)
    r = _receipts(conn, skip_symbols=frozenset({SYMBOL}))[SYMBOL]
    assert r["result"] == "skipped" and r["observado_em"] is None
    assert r["bars900_usadas"] == 0


def test_erro_isolado_por_simbolo(monkeypatch):
    conn = _conn()
    _fill(conn, SYMBOL, 0, 60)
    import engine.signals.hunter as h
    orig = h.scan_symbol_hunter

    def _boom(symbol, candles, now_epoch, *, granularity_s):
        if symbol == SYMBOL:
            raise OverflowError("gigante")
        return orig(symbol, candles, now_epoch, granularity_s=granularity_s)

    monkeypatch.setattr(h, "scan_symbol_hunter", _boom)
    r = _receipts(conn)[SYMBOL]
    assert r["result"] == "erro" and r["observado_em"] is None
    # demais pares recebem recibo normalmente
    assert len(_receipts(conn)) == 25


def test_receipt_shape_fechado():
    conn = _conn()
    # bucket FECHADO: observado_em+900 <= cutoff <= escaneado (nunca aberto)
    base = {"symbol": SYMBOL, "result": "observado", "observado_em": T0,
            "cutoff_avaliado": T0 + 900, "escaneado_em": T0 + 900,
            "bars900_usadas": 200, "cobertura_ok": True, "session_id": "s1"}
    assert record_hunter_receipt(conn, dict(base)) == 1
    # chave extra / faltando
    bad = dict(base, extra=1)
    assert record_hunter_receipt(conn, bad) == 0
    bad = dict(base); del bad["symbol"]
    assert record_hunter_receipt(conn, bad) == 0
    # enum inválido
    assert record_hunter_receipt(conn, dict(base, result="comprou")) == 0
    # observado_em=0 NUNCA; observado exige bucket; erro exige None
    assert record_hunter_receipt(conn, dict(base, observado_em=0)) == 0
    assert record_hunter_receipt(conn, dict(base, observado_em=None)) == 0
    assert record_hunter_receipt(conn, dict(base, result="erro")) == 0
    ok_erro = dict(base, result="erro", observado_em=None,
                   cutoff_avaliado=T0 + 1800, escaneado_em=T0 + 1800,
                   bars900_usadas=0, cobertura_ok=False)
    assert record_hunter_receipt(conn, ok_erro) == 1
    # session_id inválido
    assert record_hunter_receipt(conn, dict(base, session_id="")) == 0
    assert record_hunter_receipt(conn, dict(base, session_id="x\ny")) == 0
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 2


def test_ciclo_sob_authorizer_execution():
    from engine.ops.sql_allowlist import SqlAllowlist
    conn = _conn()
    _fill(conn, SYMBOL, 0, 60)
    a = SqlAllowlist("execution")
    a.install(conn)
    cutoff = T0 + 250 * G
    conn.execute("BEGIN")
    n = run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=cutoff,
                                       session_id="s1")
    conn.execute("COMMIT")
    assert n == 25 and a.denied == []
    # INSERT candles sob authorizer de execução é NEGADO
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("INSERT INTO candles VALUES ('x',60,1,1,1,1,1)")


def test_validacao_parametros():
    conn = _conn()
    cutoff = T0 + 250 * G
    with pytest.raises(ValueError):
        run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=True,
                                       session_id="s1")
    with pytest.raises(ValueError):
        run_hunter_cycle_with_receipts(conn, now_epoch=cutoff - 1,
                                       cutoff_epoch=cutoff, session_id="s1")
    with pytest.raises(ValueError):
        run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=cutoff,
                                       session_id="")
    with pytest.raises(ValueError):
        run_hunter_cycle_with_receipts(conn, now_epoch=cutoff, cutoff_epoch=cutoff,
                                       session_id=123)


def _base_ok():
    return {"symbol": SYMBOL, "result": "observado", "observado_em": T0,
            "cutoff_avaliado": T0 + 900, "escaneado_em": T0 + 900,
            "bars900_usadas": 200, "cobertura_ok": True, "session_id": "s1"}


def test_recibo_coerencia_observado_em_bucket_fechado():
    conn = _conn()
    # bucket aberto (observado_em == cutoff) NUNCA
    assert record_hunter_receipt(
        conn, dict(_base_ok(), observado_em=T0 + 900)) == 0
    # cutoff à frente do scan NUNCA
    assert record_hunter_receipt(
        conn, dict(_base_ok(), escaneado_em=T0)) == 0
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0


def test_recibo_coerencia_bars_result_cobertura():
    conn = _conn()
    # observado com 0 barras (canário B) NUNCA
    assert record_hunter_receipt(
        conn, dict(_base_ok(), bars900_usadas=0, cobertura_ok=False)) == 0
    # cobertura divergente das barras NUNCA
    assert record_hunter_receipt(
        conn, dict(_base_ok(), bars900_usadas=100, cobertura_ok=True)) == 0
    # sem_dados exige cobertura insuficiente
    assert record_hunter_receipt(
        conn, dict(_base_ok(), result="sem_dados", observado_em=None,
                   bars900_usadas=200, cobertura_ok=True)) == 0
    ok_sd = dict(_base_ok(), result="sem_dados", observado_em=None,
                 bars900_usadas=49, cobertura_ok=False, session_id="s-sd")
    assert record_hunter_receipt(conn, ok_sd) == 1
    # erro/skipped: 0 barras e sem bucket
    assert record_hunter_receipt(
        conn, dict(_base_ok(), result="erro", observado_em=None,
                   bars900_usadas=3, cobertura_ok=False)) == 0
    ok_erro = dict(_base_ok(), result="erro", observado_em=None,
                   bars900_usadas=0, cobertura_ok=False, session_id="s-erro")
    assert record_hunter_receipt(conn, ok_erro) == 1
    # sem_padrao/gap exigem o mínimo do runner
    assert record_hunter_receipt(
        conn, dict(_base_ok(), result="sem_padrao", bars900_usadas=49,
                   cobertura_ok=False)) == 0
    ok_sp = dict(_base_ok(), result="sem_padrao", bars900_usadas=50,
                 cobertura_ok=False, session_id="s-sp")
    assert record_hunter_receipt(conn, ok_sp) == 1
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 3
