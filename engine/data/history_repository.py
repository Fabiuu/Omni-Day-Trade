"""Repositório histórico somente leitura (perfil contract120, desenho dev A).

Manifesto + páginas de OHLC base 60s e agregação determinística para
granularidades maiores. Nunca inventa dado: bucket incompleto, com gap ou
com duplicata é indisponível; volume é null (a tabela local não tem volume);
vela em formação nunca entra (cutoff obrigatório). Sem rede, sem escrita,
sem download automático.

Buckets UTC ancorados no epoch 0: [floor(epoch/g)*g, +g). Agregado exige
exatamente g/60 barras base consecutivas. Heikin-Ashi é derivado recursivo
com seed/janela declarados e NUNCA é spot de entrada/saída nem settlement.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3

BASE_GRANULARITY_S = 60
ALLOWED_GRANULARITIES = (60, 120, 180, 300, 600, 900, 1800, 3600)
MAX_BARS_PER_PAGE = 512
MAX_PAGES_PER_DECISION = 8
HEIKIN_ASHI_VERSION = "heikin_ashi_v1"


def validate_granularity(value) -> int:
    if type(value) is not int or value not in ALLOWED_GRANULARITIES:
        raise ValueError("granularity_s fora da allowlist " +
                         str(ALLOWED_GRANULARITIES))
    return value


def _valid_base_row(row) -> bool:
    epoch, o, h, l, c = row
    if type(epoch) is not int or epoch < 0 or epoch % BASE_GRANULARITY_S != 0:
        return False
    for v in (o, h, l, c):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return False
    return h >= l and h >= o >= l and h >= c >= l and o > 0 and c > 0


def aggregate_bars(rows, granularity_s: int, cutoff_epoch: int):
    """Agrega barras base 60s em buckets UTC de granularity_s.

    rows: iterável de (epoch, open, high, low, close) base 60, qualquer ordem.
    cutoff_epoch: instante da decisão; bucket só entra se bucket+g <= cutoff
    (vela em formação nunca é usada).
    Retorna (bars, unavailable): bars em ordem crescente de bucket;
    unavailable = buckets descartados (incompletos, gap, duplicata, sujos).
    """
    g = validate_granularity(granularity_s)
    if type(cutoff_epoch) is not int or cutoff_epoch < 0:
        raise ValueError("cutoff_epoch inteiro obrigatório")
    buckets: dict[int, dict[int, list]] = {}
    for row in rows:
        if not _valid_base_row(row):
            continue
        epoch = row[0]
        buckets.setdefault((epoch // g) * g, {}).setdefault(epoch, []).append(row)
    bars, unavailable = [], []
    need = g // BASE_GRANULARITY_S
    for bucket in sorted(buckets):
        if bucket + g > cutoff_epoch:
            continue  # vela ainda em formação: fora, silenciosamente
        slots = buckets[bucket]
        expected = [bucket + i * BASE_GRANULARITY_S for i in range(need)]
        if (sorted(slots) != expected
                or any(len(slots[e]) != 1 for e in expected)):
            unavailable.append({"bucket_start": bucket, "reason": "gap_or_duplicate"})
            continue
        seq = [slots[e][0] for e in expected]
        bars.append({
            "epoch": bucket, "granularity_s": g,
            "open": float(seq[0][1]), "high": float(max(r[2] for r in seq)),
            "low": float(min(r[3] for r in seq)), "close": float(seq[-1][4]),
            "volume": None,  # tabela local não tem volume; nunca zero inventado
            "closed_at": bucket + g, "derived": False,
        })
    return bars, unavailable


def heikin_ashi(bars, *, seed_epoch: int | None = None):
    """Heikin-Ashi derivado e marcado (heikin_ashi_v1). Determinístico para
    a mesma janela+seed: a seed é o primeiro bar da janela (ou seed_epoch
    declarado). NUNCA usar como spot de entrada/saída nem settlement."""
    if seed_epoch is not None and type(seed_epoch) is not int:
        raise ValueError("seed_epoch inteiro")
    out = []
    prev_o = prev_c = None
    for bar in bars:
        if seed_epoch is not None and bar["epoch"] < seed_epoch:
            continue
        ha_close = (bar["open"] + bar["high"] + bar["low"] + bar["close"]) / 4.0
        ha_open = (bar["open"] + bar["close"]) / 2.0 if prev_o is None else (prev_o + prev_c) / 2.0
        out.append({**bar, "open": ha_open, "close": ha_close,
                    "high": max(bar["high"], ha_open, ha_close),
                    "low": min(bar["low"], ha_open, ha_close),
                    "derived": True, "algorithm": HEIKIN_ASHI_VERSION,
                    "seed_epoch": seed_epoch if seed_epoch is not None else bar["epoch"]})
        prev_o, prev_c = ha_open, ha_close
    return out


def _base_rows(conn: sqlite3.Connection, symbol: str, start: int | None = None,
               end: int | None = None, max_rows: int | None = None):
    sql = ("SELECT epoch, open, high, low, close FROM candles"
           " WHERE symbol=? AND granularity_s=?")
    params: list = [symbol, BASE_GRANULARITY_S]
    if start is not None:
        sql += " AND epoch>=?"
        params.append(start)
    if end is not None:
        sql += " AND epoch<?"
        params.append(end)
    sql += " ORDER BY epoch"
    if max_rows is not None:
        # leitura BOUNDED: nunca varre a janela inteira além do necessário
        if type(max_rows) is not int or max_rows <= 0:
            raise ValueError("max_rows inválido")
        sql += " LIMIT ?"
        params.append(max_rows)
    return conn.execute(sql, params).fetchall()


def _gaps(epochs) -> list[dict]:
    return [{"start": a, "end": b}
            for a, b in zip(epochs, epochs[1:])
            if b - a > BASE_GRANULARITY_S]


def manifest(conn: sqlite3.Connection, symbol: str) -> dict:
    """Cobertura local do ativo: início/fim, lacunas, contagens, digest.
    Somente leitura; o agente percorre janelas até cobrir o que existe."""
    rows = _base_rows(conn, symbol)
    digest = hashlib.sha256()
    for r in rows:
        digest.update(json.dumps([r[0], r[1], r[2], r[3], r[4]],
                                 separators=(",", ":")).encode() + b"\n")
    epochs = [int(r[0]) for r in rows]
    return {
        "schema": "omnidayt.history_manifest.v1",
        "symbol": symbol, "base_granularity_s": BASE_GRANULARITY_S,
        "bars": len(rows),
        "start_epoch": epochs[0] if epochs else None,
        "end_epoch": epochs[-1] + BASE_GRANULARITY_S if epochs else None,
        "gaps": _gaps(epochs),
        "source": "local_sqlite:candles",
        "digest_sha256": digest.hexdigest(),
    }


def fetch_page(conn: sqlite3.Connection, symbol: str, granularity_s: int,
               start_epoch: int, end_epoch: int, *, cutoff_epoch: int,
               cursor: int | None = None, limit: int = MAX_BARS_PER_PAGE,
               heikin: bool = False) -> dict:
    """Uma página de barras (agregadas se g>60), ascendente, somente leitura.
    cursor: epoch do último bucket da página anterior (exclusivo).
    missing: buckets indisponíveis + lacunas do manifesto dentro da janela."""
    g = validate_granularity(granularity_s)
    if type(start_epoch) is not int or type(end_epoch) is not int or not start_epoch < end_epoch:
        raise ValueError("janela de histórico inválida")
    if type(limit) is not int or not 1 <= limit <= MAX_BARS_PER_PAGE:
        raise ValueError("limite de página fora do teto")
    # leitura BOUNDED com cursor de RETOMADA (bucket alinhado, INCLUSIVO):
    # next_cursor = primeiro bucket não processado por inteiro (entregue ou
    # descartado-completo); bucket cortado pelo LIMIT é relido INTEIRO —
    # gaps/duplicatas/sujos NUNCA fingem fim nem perdem bucket
    need = g // BASE_GRANULARITY_S
    max_rows = (limit + 1) * need
    scan_start = cursor if cursor is not None else start_epoch
    rows = _base_rows(conn, symbol, scan_start, end_epoch, max_rows=max_rows)
    bars, unavailable = aggregate_bars(rows, g, cutoff_epoch)
    if heikin:
        # HA derivado SÓ da página, sem fingir continuidade histórica global
        bars = heikin_ashi(bars)
    page, nxt = bars[:limit], None
    if len(bars) > limit:
        nxt = page[-1]["epoch"] + g  # último entregue está completo: segue
    elif len(rows) == max_rows and rows:
        last_bucket = (int(rows[-1][0]) // g) * g
        delivered = {b["epoch"] for b in bars}
        if last_bucket in delivered:
            nxt = last_bucket + g  # bucket do fim completo: segue do próximo
        else:
            nxt = last_bucket  # bucket cortado pelo LIMIT: relê INTEIRO
    missing = list(unavailable)
    epochs = [int(r[0]) for r in rows]
    missing += [{"start": a, "end": b, "reason": "gap"}
                for a, b in zip(epochs, epochs[1:])
                if b - a > BASE_GRANULARITY_S]
    page_out: dict = {
        "schema": "omnidayt.history_page.v1",
        "symbol": symbol, "granularity_s": g,
        "bars": page, "bar_count": len(page),
        "next_cursor": nxt, "partial_history": bool(missing),
        "missing": missing,
        "limits": {"max_bars_per_page": MAX_BARS_PER_PAGE,
                   "max_pages_per_decision": MAX_PAGES_PER_DECISION},
    }
    if heikin:
        page_out["ha_continuity"] = "page_local_only"  # nunca HA global fingido
    return page_out
