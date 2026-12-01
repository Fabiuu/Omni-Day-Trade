"""Caçador: varredura ampla e contínua dos 25 pares reais. SHADOW-ONLY.

Decisões registradas do projeto:
  1. Cadência: observar os 25 pares a cada ciclo 15+15.
  2. Registro mínimo: par, padrão observado, timeframe e horário.
  3. Detectores: somente sweep/retest na primeira rodada.

O caçador OBSERVA: não vota (seleção 9+2 intocável), não marca setup (o
pipeline existente continua o único marcador), não gera sinal, não toca
ordem, conta, endpoint ou qualquer caminho LIVE. Acesso a dados: SOMENTE
SELECTs na tabela local `candles` (fetch_page é só leitura, mesmo padrão do
ciclo); a única escrita é INSERT de linhas 'hunter_observation' no journal,
DENTRO da transação do caller via SAVEPOINT — o caçador nunca commita nem
faz rollback de transação alheia (shadow não assume a transação do ciclo).
Falhas por símbolo são absorvidas; o ciclo nunca falha por causa do caçador
(gate HUNTER_ENABLED, default OFF — ativar em passo revisado separado, com
os aceites 15+15 verificados).
"""
from __future__ import annotations

import json
import math
import sqlite3

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.signals.sweep_retest import detect_sweep_retests

HUNTER_ENABLED = False  # gate de runtime, default OFF (ativar em passo revisado)
HUNTER_GRANULARITY_S = 900  # 15m — decisão 1 (ciclo 15+15)
HUNTER_HISTORY_BARS = 200
HUNTER_REF_EXCLUDE_RECENT = 20  # nível de referência vem da janela menos recente
HUNTER_MAX_EVENTS_PER_SYMBOL = 3
HUNTER_MAX_RETEST_CANDLES = 20
HUNTER_PATTERNS = frozenset({"sweep_retest_low", "sweep_retest_high"})


def _finite_num(v) -> bool:
    """Número finito utilizável: int/float sem bool; int gigante não passa
    (explodiria na conversão p/ float); isfinite protegido."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    if isinstance(v, int) and abs(v) >= 2**53:
        return False
    try:
        return bool(math.isfinite(v))
    except (OverflowError, ValueError):
        return False


def _series_integrity(candles: list) -> bool:
    """Histórico íntegro: epochs int estritamente crescentes em passos exatos
    de uma granularidade int uniforme. Histórico misturado/fora de ordem é
    rejeitado aqui; velas futuras/não fechadas o detector rejeita."""
    if not candles:
        return False
    g = None
    prev = None
    for c in candles:
        if type(getattr(c, "epoch", None)) is not int or type(getattr(c, "granularity_s", None)) is not int:
            return False
        if c.granularity_s <= 0:
            return False
        if g is None:
            g = c.granularity_s
        elif c.granularity_s != g:
            return False
        if prev is not None and c.epoch != prev + g:
            return False
        prev = c.epoch
    return True


def derive_reference_levels(candles: list, current_epoch: int) -> tuple[float, float, int] | None:
    """Níveis de referência determinísticos a partir de candles fechados.

    Janela de referência: todos menos os HUNTER_REF_EXCLUDE_RECENT mais
    recentes (o nível precisa ser "antigo" para sweep/retest fazer sentido),
    restrita a candles FECHADOS em current_epoch. Exige série íntegra
    (epochs estritamente crescentes em passos da granularidade uniforme).
    Retorna (level_high, level_low, level_known_at) ou None se inviável.
    level_known_at = fechamento (epoch+granularity) do último candle fechado
    da janela de referência — o nível só existe a partir dali (causalidade).
    """
    if not _series_integrity(candles):
        return None
    if len(candles) < HUNTER_REF_EXCLUDE_RECENT + 10:
        return None
    ref = [c for c in candles[:-HUNTER_REF_EXCLUDE_RECENT]
           if c.epoch + c.granularity_s <= current_epoch]
    if len(ref) < 10:
        return None
    highs = [c.high for c in ref]
    lows = [c.low for c in ref]
    if not all(_finite_num(v) for v in highs + lows):
        return None
    level_high = max(highs)
    level_low = min(lows)
    if level_high <= 0 or level_low <= 0 or level_low >= level_high:
        return None
    level_known_at = int(ref[-1].epoch) + int(ref[-1].granularity_s)
    return (float(level_high), float(level_low), level_known_at)


def scan_symbol_hunter(symbol: str, candles: list, current_epoch: int,
                       *, granularity_s: int = HUNTER_GRANULARITY_S) -> list:
    """Observações sweep/retest de UM símbolo. Pura, sem I/O. Lista vazia se nada."""
    if type(current_epoch) is not int:
        raise ValueError("current_epoch deve ser int (epoch UTC)")
    if any(getattr(c, "symbol", None) != symbol or getattr(c, "granularity_s", None) != granularity_s
           for c in candles):
        return []  # candles não correspondem ao símbolo/granularidade declarados
    levels = derive_reference_levels(candles, current_epoch)
    if levels is None:
        return []
    level_high, level_low, level_known_at = levels
    span = level_high - level_low
    tolerance = span * 0.05
    if not math.isfinite(tolerance) or tolerance <= 0:
        return []
    observations = []
    for side, level in (("low", level_low), ("high", level_high)):
        try:
            result = detect_sweep_retests(
                candles, current_epoch,
                level=level, level_known_at=level_known_at,
                sweep_side=side, retest_tolerance=tolerance,
                max_retest_candles=HUNTER_MAX_RETEST_CANDLES)
        except (ValueError, TypeError):
            continue
        if not result.available:
            continue
        for event in result.events:
            observations.append({
                "symbol": symbol,
                "pattern": f"sweep_retest_{side}",
                "timeframe_s": granularity_s,
                "observed_epoch": int(event.retest_confirmed_at),
                "level": float(event.level),
                "sweep_epoch": int(event.sweep_epoch),
                "retest_epoch": int(event.retest_epoch),
            })
    observations.sort(key=lambda o: o["observed_epoch"], reverse=True)
    return observations[:HUNTER_MAX_EVENTS_PER_SYMBOL]


HUNTER_OBS_KEYS = frozenset({
    "symbol", "pattern", "timeframe_s", "observed_epoch", "level",
    "sweep_epoch", "retest_epoch",
})
HUNTER_EPOCH_MAX = 2**33  # ~ano 2242; bound superior de epochs aceitos


def _hunter_level_valid(level) -> bool:
    """level: int/float finito > 0, sem bool; int gigante não pode explodir
    na conversão para float (OverflowError)."""
    if isinstance(level, bool) or not isinstance(level, (int, float)):
        return False
    if isinstance(level, int) and abs(level) >= 2**53:
        return False
    try:
        return math.isfinite(level) and level > 0
    except (OverflowError, ValueError):
        return False


def _valid_hunter_observation(obs: dict, *, now_epoch: int) -> bool:
    """Shape FECHADO: exatamente as chaves conhecidas; tipos checados ANTES
    de qualquer lookup de conjunto (list/dict dariam TypeError); símbolo do
    universo, padrão do vocabulário, timeframe exatamente 900, epochs int
    limitados, level finito > 0, ordem causal do detector:
    sweep_epoch < retest_epoch e observed_epoch == retest_epoch + timeframe
    e observed_epoch <= now."""
    if not isinstance(obs, dict) or set(obs.keys()) != HUNTER_OBS_KEYS:
        return False
    symbol = obs["symbol"]
    if not isinstance(symbol, str) or symbol not in FOREX_UNIVERSE_20261112:
        return False
    pattern = obs["pattern"]
    if not isinstance(pattern, str) or pattern not in HUNTER_PATTERNS:
        return False
    if obs["timeframe_s"] != HUNTER_GRANULARITY_S or type(obs["timeframe_s"]) is not int:
        return False
    for key in ("observed_epoch", "sweep_epoch", "retest_epoch"):
        value = obs[key]
        if type(value) is not int or not 0 < value <= HUNTER_EPOCH_MAX:
            return False
    if not _hunter_level_valid(obs["level"]):
        return False
    if not obs["sweep_epoch"] < obs["retest_epoch"]:
        return False
    if obs["observed_epoch"] != obs["retest_epoch"] + obs["timeframe_s"]:
        return False
    if obs["observed_epoch"] > now_epoch:
        return False
    return True


def record_hunter_observations(conn: sqlite3.Connection, observations: list, *, now_ms: int) -> int:
    """Grava observações no journal (kind 'hunter_observation'), idempotente.

    OWNER/TRANSACAO: o único escritor é o ciclo 15+15 (um runner por vez);
    a gravação usa SAVEPOINT na transação do caller — NUNCA commita nem faz
    rollback de transação alheia (shadow não assume a transação do ciclo).
    Nota: quando NÃO há transação alheia aberta, o savepoint é o mais externo
    e o RELEASE efetiva a própria transação do caçador (somente os INSERTs
    dele) — pendência alheia continua intacta em qualquer caso.
    Com 0 observações, nenhuma escrita acontece. Em falha interna, faz
    rollback SOMENTE ao savepoint próprio. Dedupe exige json_valid(payload):
    um registro hunter_observation com JSON inválido não derruba o SELECT.
    Só grava observações no shape fechado exato. Nunca grava texto livre.
    """
    if type(now_ms) is not int or now_ms <= 0:
        raise ValueError("now_ms deve ser int positivo (milissegundos UTC)")
    now_epoch = now_ms // 1000
    valid = [obs for obs in observations if _valid_hunter_observation(obs, now_epoch=now_epoch)]
    if not valid:
        return 0
    inserted = 0
    conn.execute("SAVEPOINT hunter_record")
    try:
        for obs in valid:
            obs_id = f"hunt_{obs['symbol']}_{obs['pattern']}_{obs['timeframe_s']}_{obs['retest_epoch']}"
            existing = conn.execute(
                "SELECT 1 FROM journal WHERE kind='hunter_observation' AND json_valid(payload)"
                " AND json_extract(payload, '$.obs_id')=?",
                (obs_id,)).fetchone()
            if existing:
                continue
            payload = {
                "obs_id": obs_id,
                "symbol": obs["symbol"],
                "pattern": obs["pattern"],
                "timeframe_s": obs["timeframe_s"],
                "observed_epoch": obs["observed_epoch"],
                "level": float(obs["level"]),
                "sweep_epoch": obs["sweep_epoch"],
                "retest_epoch": obs["retest_epoch"],
            }
            conn.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, 'hunter_observation', ?)",
                         (now_ms, json.dumps(payload, ensure_ascii=False)))
            inserted += 1
        conn.execute("RELEASE hunter_record")
    except sqlite3.Error:
        conn.execute("ROLLBACK TO hunter_record")
        conn.execute("RELEASE hunter_record")
        raise
    return inserted


def run_hunter_cycle_observations(conn: sqlite3.Connection, *, now_epoch: int) -> int:
    """Varredura de UM ciclo: os 25 pares reais, candles locais 15m.

    Acesso: SOMENTE SELECTs em candles (fetch_page é só leitura); a única
    escrita é o journal 'hunter_observation' via SAVEPOINT na transação do
    caller (record_hunter_observations) — não é "read-only integral" e não
    commita transação alheia. Isolada por símbolo: qualquer falha pula o
    símbolo e não afeta os demais nem o ciclo. Retorna total de observações
    novas gravadas.
    """
    if type(now_epoch) is not int:
        raise ValueError("now_epoch deve ser int (epoch UTC)")
    from engine.data.history_repository import fetch_page
    from engine.models import Candle
    g = HUNTER_GRANULARITY_S
    cutoff = (now_epoch // 60) * 60  # mesmo padrão do ciclo: velas futuras nunca ancoram
    total = 0
    for symbol in sorted(FOREX_UNIVERSE_20261112):
        try:
            # O banco guarda candles na base 60; fetch_page agrega para 900.
            # Anchor e cobertura são SEMPRE da base 60 (mesmo padrão do ciclo) —
            # procurar granularity_s=900 na tabela não acharia nada e pularia
            # os 25 pares em silêncio.
            anchor_row = conn.execute(
                "SELECT MAX(epoch) FROM candles WHERE symbol=? AND granularity_s=60 AND epoch<?",
                (symbol, cutoff)).fetchone()
            if anchor_row is None or anchor_row[0] is None:
                continue
            anchor = int(anchor_row[0])
            anchor_bucket = (anchor // g) * g
            page = fetch_page(conn, symbol, g, anchor_bucket - (HUNTER_HISTORY_BARS + 1) * g,
                              anchor_bucket + g, cutoff_epoch=cutoff)
            bars = page["bars"][-HUNTER_HISTORY_BARS:]
            if len(bars) < 50:
                continue
            candles = [Candle(symbol, g, int(b["epoch"]), float(b["open"]),
                              float(b["high"]), float(b["low"]), float(b["close"]))
                       for b in bars]
            observations = scan_symbol_hunter(symbol, candles, now_epoch, granularity_s=g)
            total += record_hunter_observations(conn, observations, now_ms=now_epoch * 1000)
        except (sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
            continue
    return total
# ---------------------------------------------------------------------------
# Recibo de SCAN por par (ensaio sombra fase 0 — contrato plano v3 + Dev A).
# ---------------------------------------------------------------------------
HUNTER_RECEIPT_KIND = "hunter_scan_receipt"
HUNTER_RECEIPT_RESULTS = frozenset(
    {"observado", "sem_padrao", "sem_dados", "gap", "erro", "skipped"})
HUNTER_MIN_SCAN_BARS = 50  # mínimo do runner para escanear (barra900)
HUNTER_RECEIPT_KEYS = frozenset({
    "symbol", "result", "observado_em", "cutoff_avaliado", "escaneado_em",
    "bars900_usadas", "cobertura_ok", "session_id",
})
# result -> observado_em obrigatório? observado_em é o epoch do ÚLTIMO
# bucket900 usado no scan (NÃO retest_confirmed_at); None (nunca 0) para
# sem_dados/skipped/erro. gap tem barras -> último bucket usado.
_RECEIPT_WITH_BUCKET = frozenset({"observado", "sem_padrao", "gap"})


def _receipt_epoch_sane(value) -> bool:
    return type(value) is int and 0 < value <= HUNTER_EPOCH_MAX


def _valid_hunter_receipt(receipt: dict) -> bool:
    """Shape FECHADO do recibo: chaves exatas, result do vocabulário,
    regra observado_em (bucket usado vs None), epochs int limitados,
    bars900_usadas em 0..HUNTER_HISTORY_BARS, cobertura_ok bool,
    símbolo do universo, session_id str 1..64 imprimível."""
    if not isinstance(receipt, dict) or set(receipt.keys()) != HUNTER_RECEIPT_KEYS:
        return False
    symbol = receipt["symbol"]
    if not isinstance(symbol, str) or symbol not in FOREX_UNIVERSE_20261112:
        return False
    result = receipt["result"]
    if not isinstance(result, str) or result not in HUNTER_RECEIPT_RESULTS:
        return False
    observado_em = receipt["observado_em"]
    if result in _RECEIPT_WITH_BUCKET:
        if not _receipt_epoch_sane(observado_em):
            return False
    elif observado_em is not None:
        return False
    for key in ("cutoff_avaliado", "escaneado_em"):
        if not _receipt_epoch_sane(receipt[key]):
            return False
    cutoff = receipt["cutoff_avaliado"]
    escaneado = receipt["escaneado_em"]
    if cutoff > escaneado:
        return False  # cutoff nunca à frente do scan
    if observado_em is not None and observado_em + HUNTER_GRANULARITY_S > cutoff:
        return False  # bucket só fecha com epoch+900 <= cutoff (nunca aberto)
    bars = receipt["bars900_usadas"]
    if type(bars) is not int or not 0 <= bars <= HUNTER_HISTORY_BARS:
        return False
    if type(receipt["cobertura_ok"]) is not bool:
        return False
    if receipt["cobertura_ok"] != (bars >= HUNTER_HISTORY_BARS):
        return False  # cobertura deriva das barras, nunca diverge
    if result in _RECEIPT_WITH_BUCKET:
        if bars < HUNTER_MIN_SCAN_BARS:
            return False  # scan real exige o mínimo do runner
    elif result == "sem_dados":
        if bars >= HUNTER_MIN_SCAN_BARS:
            return False  # sem_dados é só cobertura insuficiente
    elif bars != 0:
        return False  # erro/skipped não escaneiam: 0 barras
    session_id = receipt["session_id"]
    if not isinstance(session_id, str) or not 1 <= len(session_id) <= 64:
        return False
    return all(ch.isprintable() for ch in session_id)


def _new_receipt(symbol, result, observado_em, cutoff_epoch, now_epoch, bars_used):
    return {
        "symbol": symbol,
        "result": result,
        "observado_em": observado_em,
        "cutoff_avaliado": cutoff_epoch,
        "escaneado_em": now_epoch,
        "bars900_usadas": bars_used,
        "cobertura_ok": bars_used >= HUNTER_HISTORY_BARS,
        "session_id": "",
    }


def _interior_gap900(bars: list) -> bool:
    """Buraco INTERNO na sequência de buckets900 (borda incompleta não é gap)."""
    if len(bars) < 2:
        return False
    epochs = sorted({int(b["epoch"]) for b in bars})
    expected = (epochs[-1] - epochs[0]) // HUNTER_GRANULARITY_S + 1
    return expected != len(epochs)


def _scan_one_symbol_receipt(conn, symbol, now_epoch, cutoff_epoch):
    """Varre UM símbolo e devolve o recibo (sem gravar nada além das
    observações, via record_hunter_observations com savepoint próprio)."""
    from engine.data.history_repository import fetch_page
    from engine.models import Candle
    g = HUNTER_GRANULARITY_S
    anchor_row = conn.execute(
        "SELECT MAX(epoch) FROM candles WHERE symbol=? AND granularity_s=60 AND epoch<?",
        (symbol, cutoff_epoch)).fetchone()
    if anchor_row is None or anchor_row[0] is None:
        return _new_receipt(symbol, "sem_dados", None, cutoff_epoch, now_epoch, 0)
    anchor = int(anchor_row[0])
    anchor_bucket = (anchor // g) * g
    page = fetch_page(conn, symbol, g, anchor_bucket - (HUNTER_HISTORY_BARS + 1) * g,
                      anchor_bucket + g, cutoff_epoch=cutoff_epoch)
    # Defesa em profundidade: bucket900 só fechado sse epoch+900 <= cutoff.
    bars = [b for b in page["bars"] if int(b["epoch"]) + g <= cutoff_epoch]
    bars = bars[-HUNTER_HISTORY_BARS:]
    if len(bars) < HUNTER_MIN_SCAN_BARS:
        return _new_receipt(symbol, "sem_dados", None, cutoff_epoch, now_epoch, len(bars))
    last_used = int(bars[-1]["epoch"])
    if _interior_gap900(bars):
        return _new_receipt(symbol, "gap", last_used, cutoff_epoch, now_epoch, len(bars))
    candles = [Candle(symbol, g, int(b["epoch"]), float(b["open"]),
                      float(b["high"]), float(b["low"]), float(b["close"]))
               for b in bars]
    observations = scan_symbol_hunter(symbol, candles, now_epoch, granularity_s=g)
    if observations:
        record_hunter_observations(conn, observations, now_ms=now_epoch * 1000)
        return _new_receipt(symbol, "observado", last_used, cutoff_epoch, now_epoch, len(bars))
    return _new_receipt(symbol, "sem_padrao", last_used, cutoff_epoch, now_epoch, len(bars))


def record_hunter_receipt(conn: sqlite3.Connection, receipt: dict) -> int:
    """Grava UM recibo hunter_scan_receipt, idempotente por
    (session_id, symbol, cutoff_avaliado). SAVEPOINT na transação do caller
    (mesma disciplina de record_hunter_observations: nunca commita nem faz
    rollback de transação alheia). Reexecução do mesmo ciclo grava 0.
    Retorna 1 se gravou, 0 se dedupe/inválido."""
    if not _valid_hunter_receipt(receipt):
        return 0
    conn.execute("SAVEPOINT hunter_receipt")
    try:
        existing = conn.execute(
            "SELECT 1 FROM journal WHERE kind=? AND json_valid(payload)"
            " AND json_extract(payload, '$.session_id')=?"
            " AND json_extract(payload, '$.symbol')=?"
            " AND json_extract(payload, '$.cutoff_avaliado')=?",
            (HUNTER_RECEIPT_KIND, receipt["session_id"], receipt["symbol"],
             receipt["cutoff_avaliado"])).fetchone()
        if existing:
            conn.execute("RELEASE hunter_receipt")
            return 0
        conn.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
                     (receipt["escaneado_em"] * 1000, HUNTER_RECEIPT_KIND,
                      json.dumps(receipt, ensure_ascii=False)))
        conn.execute("RELEASE hunter_receipt")
        return 1
    except sqlite3.Error:
        conn.execute("ROLLBACK TO hunter_receipt")
        conn.execute("RELEASE hunter_receipt")
        raise


def run_hunter_cycle_with_receipts(conn: sqlite3.Connection, *, now_epoch: int,
                                   cutoff_epoch: int, session_id: str,
                                   skip_symbols=frozenset()) -> int:
    """Um ciclo de varredura com recibo de scan POR PAR (25 pares).

    cutoff_epoch: cutoff UTC EXPLÍCITO do ciclo (bucket900 fechado sse
    epoch+900<=cutoff; velas futuras nunca ancoram). Exige cutoff <= now.
    Isolada por símbolo: falha vira recibo 'erro' e não afeta os demais.
    Retorna total de recibos NOVOS gravados (idempotente por sessão/cutoff).
    """
    if type(now_epoch) is not int or type(cutoff_epoch) is not int:
        raise ValueError("now_epoch/cutoff_epoch devem ser int (epoch UTC)")
    if not 0 < cutoff_epoch <= now_epoch <= HUNTER_EPOCH_MAX:
        raise ValueError("cutoff_epoch <= now_epoch exigido (faixa sã)")
    if not isinstance(session_id, str) or not 1 <= len(session_id) <= 64:
        raise ValueError("session_id str 1..64 exigido")
    if not all(ch.isprintable() for ch in session_id):
        raise ValueError("session_id deve ser imprimível")
    if not isinstance(skip_symbols, (frozenset, set, tuple, list)):
        raise ValueError("skip_symbols deve ser conjunto/lista")
    written = 0
    for symbol in sorted(FOREX_UNIVERSE_20261112):
        try:
            if symbol in skip_symbols:
                receipt = _new_receipt(symbol, "skipped", None, cutoff_epoch, now_epoch, 0)
            else:
                receipt = _scan_one_symbol_receipt(conn, symbol, now_epoch, cutoff_epoch)
        except (sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
            receipt = _new_receipt(symbol, "erro", None, cutoff_epoch, now_epoch, 0)
        receipt["session_id"] = session_id
        written += record_hunter_receipt(conn, receipt)
    return written
