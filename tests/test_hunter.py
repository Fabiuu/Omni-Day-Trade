"""Caçador (varredura shadow-only dos 25 pares reais). Offline, sem rede."""
import json
import sqlite3
import types
import pytest
from engine.models import Candle
from engine.signals.hunter import (
    HUNTER_ENABLED,
    HUNTER_PATTERNS,
    derive_reference_levels,
    record_hunter_observations,
    scan_symbol_hunter,
)
from engine.reporting import fetch_recent_hunter_observations
from engine.ui import protocol as p
G = 900
T0 = 1_700_000_100  # alinhado a buckets UTC de 900 (1700000100 % 900 == 0)
NOW = T0 + 60 * G
NOW_MS = NOW * 1000
def _c(i, o, h, l, c, symbol="frxEURUSD"):
    return Candle(symbol, G, T0 + i * G, o, h, l, c)
def _ref_candles(n=40):
    candles = []
    for i in range(n):
        o = 1.0950
        h = 1.1000 if i == 5 else 1.0980
        l = 1.0900 if i == 7 else 1.0920
        c = 1.0960
        candles.append(_c(i, o, h, l, c))
    return candles
def _quiet_recent(i):
    return _c(i, 1.0940, 1.0955, 1.0925, 1.0945)
def _sweep_retest_tail():
    candles = [_quiet_recent(i) for i in range(40, 49)]
    candles.append(_c(49, 1.0910, 1.0912, 1.0890, 1.0906))   # sweep
    candles.append(_c(50, 1.0905, 1.0911, 1.0898, 1.0907))   # retest
    return candles
def test_derive_levels_caso_normal():
    levels = derive_reference_levels(_ref_candles() + [_quiet_recent(40)], NOW)
    assert levels is not None
    level_high, level_low, known_at = levels
    assert level_high == 1.1000 and level_low == 1.0900
    assert known_at == T0 + 21 * G  # 41 candles -> ref = primeiros 21
def test_derive_levels_poucos_candles():
    assert derive_reference_levels(_ref_candles(10), NOW) is None
def test_derive_levels_nao_finitos():
    candles = _ref_candles() + [_quiet_recent(40)]
    candles[5] = _c(5, 1.0, float("nan"), 0.9, 1.0)
    assert derive_reference_levels(candles, NOW) is None
def test_derive_levels_flat():
    flat = [_c(i, 1.0, 1.0, 1.0, 1.0) for i in range(40)]
    assert derive_reference_levels(flat, NOW) is None
def test_derive_levels_granularidade_misturada_rejeitada():
    candles = _ref_candles() + [_quiet_recent(40)]
    candles[10] = Candle("frxEURUSD", 60, T0 + 10 * G, 1.09, 1.095, 1.09, 1.094)
    assert derive_reference_levels(candles, NOW) is None
def test_derive_levels_fora_de_ordem_rejeitada():
    candles = _ref_candles() + [_quiet_recent(40)]
    candles[10], candles[11] = candles[11], candles[10]
    assert derive_reference_levels(candles, NOW) is None
def test_derive_levels_ref_nao_fechada_excluida():
    # now = T0+15G: da ref (candles 0..20), só 0..14 fecharam -> known_at do i=14
    candles = _ref_candles() + [_quiet_recent(40)]
    levels = derive_reference_levels(candles, T0 + 15 * G)
    assert levels is not None
    _, _, known_at = levels
    assert known_at == T0 + 15 * G
    # nada fechado: nenhum nível
    assert derive_reference_levels(candles, T0) is None
def test_scan_detecta_sweep_retest_low():
    candles = _ref_candles() + _sweep_retest_tail()
    obs = scan_symbol_hunter("frxEURUSD", candles, NOW, granularity_s=G)
    assert len(obs) == 1
    o = obs[0]
    assert o["symbol"] == "frxEURUSD" and o["pattern"] == "sweep_retest_low"
    assert o["timeframe_s"] == G
    assert o["observed_epoch"] == T0 + 51 * G
    assert o["sweep_epoch"] == T0 + 49 * G
    assert abs(o["level"] - 1.0900) < 1e-9
def test_scan_sem_padrao_retorna_vazio():
    candles = _ref_candles() + [_quiet_recent(i) for i in range(40, 55)]
    assert scan_symbol_hunter("frxEURUSD", candles, NOW, granularity_s=G) == []
def test_scan_historico_misturado_retorna_vazio():
    candles = _ref_candles() + _sweep_retest_tail()
    candles[10] = Candle("frxEURUSD", 60, T0 + 10 * G, 1.09, 1.095, 1.09, 1.094)
    assert scan_symbol_hunter("frxEURUSD", candles, NOW, granularity_s=G) == []
def test_scan_epoch_nao_int_levanta():
    with pytest.raises(ValueError):
        scan_symbol_hunter("frxEURUSD", [], "123")
def _conn():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    return conn
def _obs(**kw):
    base = {"symbol": "frxEURUSD", "pattern": "sweep_retest_low", "timeframe_s": 900,
            "observed_epoch": T0, "level": 1.0900, "sweep_epoch": T0 - 1800,
            "retest_epoch": T0 - 900}
    base.update(kw)
    return base
def test_record_grava_e_idempotente():
    conn = _conn()
    assert record_hunter_observations(conn, [_obs()], now_ms=NOW_MS) == 1
    assert record_hunter_observations(conn, [_obs()], now_ms=NOW_MS + 1000) == 0
    rows = conn.execute("SELECT kind, payload FROM journal").fetchall()
    assert len(rows) == 1 and rows[0][0] == "hunter_observation"
    payload = json.loads(rows[0][1])
    assert payload["symbol"] == "frxEURUSD" and payload["pattern"] == "sweep_retest_low"
    assert payload["timeframe_s"] == 900 and payload["observed_epoch"] == T0
@pytest.mark.parametrize("bad", [
    _obs(symbol="PRIVATE_SYMBOL_SENTINEL"),
    _obs(symbol=[]),
    _obs(pattern="PRIVATE_PATTERN_SENTINEL"),
    _obs(pattern={}),
    _obs(timeframe_s=True),
    _obs(timeframe_s=60),
    _obs(timeframe_s="900"),
    _obs(observed_epoch="123"),
    _obs(observed_epoch=0),
    _obs(observed_epoch=2**33 + 1),
    _obs(level=float("nan")),
    _obs(level=True),
    _obs(level=0),
    _obs(level=-1.5),
    _obs(level=10**1000),
    _obs(sweep_epoch=[1]),
    _obs(sweep_epoch=T0 - 900, retest_epoch=T0 - 1800),   # ordem invertida
    _obs(observed_epoch=T0 - 450),                        # != retest + timeframe
    _obs(extra_key=1),                                    # chave extra
    ["not", "a", "dict"],
])
def test_record_recusa_shape_invalido(bad):
    conn = _conn()
    assert record_hunter_observations(conn, [bad], now_ms=NOW_MS) == 0
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
def test_record_recusa_observacao_futura():
    conn = _conn()
    assert record_hunter_observations(conn, [_obs()], now_ms=(T0 - 1) * 1000) == 0
def test_record_chave_faltante_recusada():
    conn = _conn()
    obs = _obs()
    del obs["level"]
    assert record_hunter_observations(conn, [obs], now_ms=NOW_MS) == 0
def test_record_now_ms_invalido_levanta():
    with pytest.raises(ValueError):
        record_hunter_observations(_conn(), [_obs()], now_ms="x")
    with pytest.raises(ValueError):
        record_hunter_observations(_conn(), [_obs()], now_ms=0)
def test_record_nao_commita_transacao_alheia(tmp_path):
    db = str(tmp_path / "t.db")
    conn1 = sqlite3.connect(db)
    conn1.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    conn1.execute("CREATE TABLE baseline (v TEXT)")
    conn1.commit()
    conn1.execute("INSERT INTO baseline VALUES ('PENDING_SENTINEL')")  # transação alheia aberta
    assert record_hunter_observations(conn1, [_obs()], now_ms=NOW_MS) == 1
    conn2 = sqlite3.connect(db)
    assert conn2.execute("SELECT COUNT(*) FROM baseline").fetchone()[0] == 0
    assert conn2.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
    conn2.close()
    conn1.commit()
    conn3 = sqlite3.connect(db)
    assert conn3.execute("SELECT COUNT(*) FROM baseline").fetchone()[0] == 1
    assert conn3.execute("SELECT COUNT(*) FROM journal WHERE kind='hunter_observation'").fetchone()[0] == 1
def test_record_vazio_nao_escreve_nem_commita(tmp_path):
    db = str(tmp_path / "t.db")
    conn1 = sqlite3.connect(db)
    conn1.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    conn1.execute("CREATE TABLE baseline (v TEXT)")
    conn1.commit()
    conn1.execute("INSERT INTO baseline VALUES ('PENDING_SENTINEL')")
    assert record_hunter_observations(conn1, [], now_ms=NOW_MS) == 0
    conn2 = sqlite3.connect(db)
    assert conn2.execute("SELECT COUNT(*) FROM baseline").fetchone()[0] == 0
    assert conn2.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
def test_record_json_invalido_nao_derruba_dedupe():
    conn = _conn()
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (500,'hunter_observation','{bad json')")
    assert record_hunter_observations(conn, [_obs()], now_ms=NOW_MS) == 1
def test_fetch_ordem_limit_e_campos():
    conn = _conn()
    record_hunter_observations(conn, [_obs()], now_ms=NOW_MS)
    record_hunter_observations(conn, [_obs(retest_epoch=T0, observed_epoch=T0 + 900)], now_ms=NOW_MS + 1000)
    items = fetch_recent_hunter_observations(conn, 10)
    assert [i["ts"] for i in items] == [NOW_MS + 1000, NOW_MS]
    assert set(items[0]) == {"ts", "par", "padrao", "timeframe_s", "observado_epoch", "level"}
    assert items[0]["par"] == "frxEURUSD" and items[0]["padrao"] == "sweep_retest_low"
def test_fetch_simbolo_e_padrao_fora_da_allowlist():
    conn = _conn()
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (1000,'hunter_observation',?)",
                 (json.dumps({"symbol": "PRIVATE_SYMBOL_SENTINEL", "pattern": "PRIVATE_PATTERN_SENTINEL",
                              "timeframe_s": 900, "observed_epoch": 1, "level": 1.0}),))
    items = fetch_recent_hunter_observations(conn)
    assert items[0]["par"] == "desconhecido" and items[0]["padrao"] == "desconhecido"
    blob = json.dumps(items, ensure_ascii=False)
    assert "PRIVATE_SYMBOL_SENTINEL" not in blob and "PRIVATE_PATTERN_SENTINEL" not in blob
@pytest.mark.parametrize("raw", ["[]", "null", "1", '"text"'])
def test_fetch_payload_nao_dict_ignorado(raw):
    conn = _conn()
    record_hunter_observations(conn, [_obs()], now_ms=NOW_MS)
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (2000,'hunter_observation',?)", (raw,))
    assert [i["ts"] for i in fetch_recent_hunter_observations(conn)] == [NOW_MS]
def test_fetch_json_invalido_nao_esconde_validos():
    conn = _conn()
    record_hunter_observations(conn, [_obs()], now_ms=NOW_MS)
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (2000,'hunter_observation','{bad json')")
    assert [i["ts"] for i in fetch_recent_hunter_observations(conn)] == [NOW_MS]
# nan não entra no teste do reader: json.dumps(nan) = "NaN", que json_valid rejeita
# (linha ignorada antes do parse) — o caso nan é coberto no writer.
@pytest.mark.parametrize("bad_level", [True, "1.0", [1.0], 10**1000])
def test_fetch_level_invalido_vira_none(bad_level):
    conn = _conn()
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (1000,'hunter_observation',?)",
                 (json.dumps({"symbol": "frxEURUSD", "pattern": "sweep_retest_low",
                              "timeframe_s": 900, "observed_epoch": 1, "level": bad_level}),))
    assert fetch_recent_hunter_observations(conn)[0]["level"] is None
@pytest.mark.parametrize("bad", [True, 0, -1, 101, 1.5, "10", None])
def test_fetch_limit_validation(bad):
    with pytest.raises(ValueError):
        fetch_recent_hunter_observations(_conn(), bad)
def test_gate_runtime_default_off():
    assert HUNTER_ENABLED is False
def test_hook_gate_off_nao_chama_nem_escreve(monkeypatch):
    import engine.signals.hunter as h
    from engine.orchestrator import Orchestrator
    called = []
    monkeypatch.setattr(h, "run_hunter_cycle_observations", lambda *a, **k: called.append(1))
    dummy = types.SimpleNamespace(conn=_conn())
    Orchestrator._maybe_run_hunter(dummy)
    assert called == []
    assert dummy.conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
def test_hook_gate_on_chama_e_falha_absorvida(monkeypatch):
    import engine.signals.hunter as h
    from engine.orchestrator import Orchestrator
    called = []
    def boom(conn, *, now_epoch):
        called.append(now_epoch)
        raise RuntimeError("boom")
    monkeypatch.setattr(h, "run_hunter_cycle_observations", boom)
    monkeypatch.setattr(h, "HUNTER_ENABLED", True)
    dummy = types.SimpleNamespace(conn=_conn())
    Orchestrator._maybe_run_hunter(dummy)  # não levanta
    assert len(called) == 1 and isinstance(called[0], int)
def test_topico_gated_off_por_padrao():
    conn = _conn()
    record_hunter_observations(conn, [_obs()], now_ms=NOW_MS)
    snap = p.snapshot(conn, now_ms=5000)
    assert "cacador.observacoes" not in snap["data"] and "cacador.observacoes" not in snap["absent"]
    snap = p.snapshot(conn, now_ms=5000, hunter_enabled=True)
    assert snap["data"]["cacador.observacoes"]["items"][0]["ts"] == NOW_MS
    snap = p.snapshot(conn, now_ms=5000, hunter_enabled=False)
    assert "cacador.observacoes" not in snap["data"]
def test_topico_ausente_sem_journal():
    conn = sqlite3.connect(":memory:")
    assert p.topic_cacador_observacoes(conn) is None
def test_gate_ligado_sem_journal_marca_absent():
    conn = sqlite3.connect(":memory:")
    snap = p.snapshot(conn, now_ms=5000, hunter_enabled=True)
    assert "cacador.observacoes" in snap["absent"]
def test_derive_levels_int_gigante_rejeitado_sem_overflow():
    candles = _ref_candles() + [_quiet_recent(40)]
    candles[5] = _c(5, 1.0, 10**1000, 0.9, 1.0)
    assert derive_reference_levels(candles, NOW) is None
def test_scan_symbol_nao_corresponde_aos_candles():
    candles = _ref_candles() + _sweep_retest_tail()
    assert scan_symbol_hunter("frxGBPUSD", candles, NOW, granularity_s=G) == []
def test_scan_granularidade_nao_corresponde():
    candles = _ref_candles() + _sweep_retest_tail()
    assert scan_symbol_hunter("frxEURUSD", candles, NOW, granularity_s=60) == []
@pytest.mark.parametrize("field,bad", [("timeframe_s", -1), ("timeframe_s", 60), ("timeframe_s", 899),
                                        ("observed_epoch", -1), ("observed_epoch", 2**33 + 1),
                                        ("level", -1), ("level", 0)])
def test_fetch_campos_fora_do_perfil_viram_none(field, bad):
    conn = _conn()
    payload = {"symbol": "frxEURUSD", "pattern": "sweep_retest_low",
               "timeframe_s": 900, "observed_epoch": 1, "level": 1.0}
    payload[field] = bad
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (1000,'hunter_observation',?)",
                 (json.dumps(payload),))
    item = fetch_recent_hunter_observations(conn)[0]
    key = {"timeframe_s": "timeframe_s", "observed_epoch": "observado_epoch", "level": "level"}[field]
    assert item[key] is None
def _insert_base60_bucket(conn, symbol, bucket, o, h, l, c):
    # 15 candles base60 por bucket 900: open do primeiro, close do último,
    # high/low nos intermediários — agregação resulta no OHLC do bucket
    mid = (h + l) / 2
    for i in range(15):
        if i == 0:
            row = (o, o, o, o)
        elif i == 14:
            row = (c, c, c, c)
        else:
            row = (mid, h, l, mid)
        conn.execute("INSERT INTO candles VALUES (?,?,?,?,?,?,?)",
                     (symbol, 60, bucket + i * 60, *row))
def _base60_conn(with_pattern=True):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT, open REAL, high REAL, low REAL, close REAL)")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    if with_pattern:
        for candle in _ref_candles() + _sweep_retest_tail():
            _insert_base60_bucket(conn, "frxEURUSD", candle.epoch,
                                  candle.open, candle.high, candle.low, candle.close)
    return conn
def test_runner_end_to_end_base60_detecta_padrao():
    from engine.signals.hunter import run_hunter_cycle_observations
    conn = _base60_conn()
    before = conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
    n = run_hunter_cycle_observations(conn, now_epoch=NOW)
    assert n == 1
    rows = conn.execute("SELECT payload FROM journal WHERE kind='hunter_observation'").fetchall()
    assert len(rows) == 1
    payload = json.loads(rows[0][0])
    assert payload["symbol"] == "frxEURUSD" and payload["pattern"] == "sweep_retest_low"
    assert payload["timeframe_s"] == 900 and payload["observed_epoch"] == T0 + 51 * G
    # nenhum INSERT/UPDATE em candles
    assert conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0] == before
def test_runner_base900_sem_base60_nao_inventa_cobertura():
    from engine.signals.hunter import run_hunter_cycle_observations
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT, open REAL, high REAL, low REAL, close REAL)")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    for candle in _ref_candles() + _sweep_retest_tail():
        conn.execute("INSERT INTO candles VALUES (?,?,?,?,?,?,?)",
                     ("frxEURUSD", 900, candle.epoch, candle.open, candle.high, candle.low, candle.close))
    assert run_hunter_cycle_observations(conn, now_epoch=NOW) == 0
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
def test_runner_sem_candles_retorna_zero():
    from engine.signals.hunter import run_hunter_cycle_observations
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT, open REAL, high REAL, low REAL, close REAL)")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    assert run_hunter_cycle_observations(conn, now_epoch=NOW) == 0
