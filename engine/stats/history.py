"""Cálculo offline de estatísticas por regime e situações semelhantes."""
from __future__ import annotations

import csv
import math
import sqlite3
from datetime import datetime, timezone

from engine.models import Candle
from engine.signals.indicators import compute_indicators, detect_regime


def _epoch_seconds(value: int) -> int:
    # A amostra é rotulada em ms, mas contém timestamps em microssegundos.
    return int(value / (1_000_000 if value > 10**14 else 1_000))


def load_csv_candles(path: str, symbol: str, granularity_s: int = 60) -> list[Candle]:
    candles = []
    with open(path, newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            epoch = _epoch_seconds(int(row["open_time_ms"]))
            candles.append(Candle(symbol, granularity_s, epoch, *(float(row[key]) for key in ("open", "high", "low", "close"))))
    return sorted(candles, key=lambda candle: candle.epoch)


def _historical(candles: list[Candle]):
    for index in range(49, len(candles) - 1):
        window = candles[index - 49:index + 1]
        indicators = compute_indicators(window)
        regime = detect_regime(window, indicators).value
        current, following = candles[index], candles[index + 1]
        yield current, indicators, regime, following


def compute_regime_hour_table(conn: sqlite3.Connection, symbol: str, granularity_s: int = 300) -> int:
    rows: dict[tuple[str, int], list[int]] = {}
    db_rows = conn.execute(
        "SELECT epoch, open, high, low, close FROM candles WHERE symbol=? AND granularity_s=? ORDER BY epoch",
        (symbol, granularity_s),
    ).fetchall()
    candles = [Candle(symbol, granularity_s, int(row[0]), *map(float, row[1:])) for row in db_rows]
    for index, (current, _, regime, following) in enumerate(_historical(candles), start=49):
        key = (regime, datetime.fromtimestamp(current.epoch, timezone.utc).hour)
        counts = rows.setdefault(key, [0, 0])
        counts[0] += 1
        direction = following.close - current.close
        measured = current.close - candles[index - 1].close
        if direction != 0 and measured != 0 and (direction > 0) == (measured > 0):
            counts[1] += 1
    conn.executemany(
        "INSERT INTO stats_regime_hour(symbol, regime, hour_utc, samples, wins) VALUES(?,?,?,?,?) "
        "ON CONFLICT(symbol, regime, hour_utc) DO UPDATE SET samples=excluded.samples, wins=excluded.wins",
        [(symbol, regime, hour, values[0], values[1]) for (regime, hour), values in rows.items()],
    )
    conn.commit()
    return len(rows)


def similar_situations(candles: list[Candle], k: int = 20) -> dict:
    empty = {"n": 0, "win_rate_up": 0.0, "win_rate_down": 0.0, "avg_move_next": 0.0, "regime": "unknown", "hour_utc": 0}
    if k <= 0 or len(candles) < 51:
        return empty
    ordered = sorted(candles, key=lambda candle: candle.epoch)
    points = []
    for current, indicators, regime, following in _historical(ordered):
        close = current.close
        vector = [indicators["rsi_14"], indicators["adx_14"], indicators["atr_14"] / close, indicators["ema_20"] - indicators["ema_50"]]
        points.append((vector, (following.close - close) / close))
    target = points[-1][0]
    means = [sum(point[0][i] for point in points) / len(points) for i in range(4)]
    scales = [math.sqrt(sum((point[0][i] - means[i]) ** 2 for point in points) / len(points)) or 1.0 for i in range(4)]
    neighbors = sorted(points[:-1], key=lambda point: sum(((point[0][i] - target[i]) / scales[i]) ** 2 for i in range(4)))[:k]
    if not neighbors:
        return empty
    moves = [point[1] for point in neighbors]
    current = ordered[-1]
    indicators = compute_indicators(ordered[-50:])
    regime = detect_regime(ordered[-50:], indicators).value
    return {"n": len(neighbors), "win_rate_up": sum(move > 0 for move in moves) / len(moves),
            "win_rate_down": sum(move < 0 for move in moves) / len(moves),
            "avg_move_next": sum(moves) / len(moves), "regime": regime,
            "hour_utc": datetime.fromtimestamp(current.epoch, timezone.utc).hour}
