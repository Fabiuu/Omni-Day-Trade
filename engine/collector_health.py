"""Observação local de frescor dos registros persistidos pelos coletores."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
import os

import jsonschema

from engine.alerts import AlertQueue, _default_queue, enqueue_deduplicated


DEFAULT_LIMITS = {
    "rss_sentiment": 7200,
    "economic_calendar": 86400,
    "deriv_ticks": 300,
}
DEDUP_WINDOW_S = 21600
SOURCE_LABELS = {
    "rss_sentiment": "sentimento RSS",
    "economic_calendar": "calendário econômico",
    "deriv_candles": "candles Deriv",
    "deriv_ticks": "ticks Deriv",
}


_CONFIG_SCHEMA = {
    "type": "object",
    "additionalProperties": {"type": "number", "exclusiveMinimum": 0},
}


def _load_external_config(config_path=None):
    """Carrega limiares do config externo.

    Arquivo AUSENTE: usa DEFAULT_LIMITS (comportamento antigo, silencioso).
    Arquivo PRESENTE mas invalido (JSON quebrado, ilegível ou fora do schema):
    FAIL-CLOSED — erro claro no log + alerta na fila, e levanta ValueError.
    NUNCA segue com limiares padrão em silêncio.
    """
    if config_path is None:
        config_path = os.path.join(os.path.dirname(__file__), "..", "config", "collector_health.json")
    if not os.path.exists(config_path):
        return DEFAULT_LIMITS.copy()
    try:
        with open(config_path, 'r') as f:
            external_config = json.load(f)
    except (json.JSONDecodeError, IOError, OSError) as e:
        motivo = f"{config_path}: {e}"
        print(f"ERROR collector_health config invalido: {motivo}")
        raise ValueError(f"collector_health config invalido: {motivo}") from e
    try:
        jsonschema.validate(external_config, _CONFIG_SCHEMA)
    except jsonschema.ValidationError as e:
        motivo = f"{config_path}: fora do schema: {e.message}"
        print(f"ERROR collector_health config invalido: {motivo}")
        raise ValueError(f"collector_health config invalido: {motivo}") from e
    merged_config = DEFAULT_LIMITS.copy()
    merged_config.update(external_config)
    return merged_config


def _valid_epoch(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, str) and not value.replace(".", "", 1).isdigit():
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            result = parsed.timestamp()
        else:
            result = float(value)
        # Some persisted provider timestamps are milliseconds.
        if result > 100_000_000_000:
            result /= 1000
        return result if result >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _rows(conn, table: str, columns: str):
    try:
        return conn.execute(f"SELECT {columns} FROM {table}").fetchall()
    except sqlite3.OperationalError as exc:
        message = str(exc).lower()
        if "no such table" in message or "no such column" in message:
            return None
        raise


def _limit(limits, source, default):
    if not isinstance(limits, dict):
        return default
    value = limits.get(source, default)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else default


async def check_collector_health(conn, limits=None, *, now=None, queue: AlertQueue | None = None) -> int:
    """Enfileira alertas de frescor; retorna a quantidade efetivamente enfileirada."""
    now = time.time() if now is None else float(now)
    queue = queue or _default_queue
    
    # Carrega config externo se não foi fornecido explicitamente
    if limits is None:
        try:
            limits = _load_external_config()
        except ValueError as e:
            await enqueue_deduplicated(
                conn, queue, str(e), alert_type="collector_health_config",
                target="config", window_s=DEDUP_WINDOW_S, now=now)
            raise
    else:
        limits = limits or {}
    
    streams: dict[tuple[str, str], tuple[float, float] | None] = {}
    seen_sources: set[str] = set()

    def add(source, target, timestamp, threshold):
        seen_sources.add(source)
        epoch = _valid_epoch(timestamp)
        if epoch is None or epoch > now:
            return
        key = (source, target)
        old = streams.get(key)
        if old is None or epoch > old[0]:
            streams[key] = (epoch, threshold)

    # Defaults to unavailable for known sources, then valid rows replace it.
    known = {"economic_calendar": 86400,
             "rss_sentiment": 7200, "deriv_ticks": 300, "deriv_candles": 300}
    for source, default in known.items():
        streams[(source, source)] = None
    for source, table, col, target_col in (
        ("economic_calendar", "economic_calendar_events", "epoch", None),
        ("rss_sentiment", "news_sentiment_items", "fetched_at", "source"),
        ("deriv_ticks", "ticks", "epoch", "symbol"),
    ):
        columns = f"{target_col}, {col}" if target_col else col
        rows = _rows(conn, table, columns)
        if rows is not None:
            for row in rows:
                target = str(row[0]) if target_col else source
                stamp = row[1] if target_col else row[0]
                add(source, target, stamp, _limit(limits, source, known[source]))
    rows = _rows(conn, "candles", "symbol, granularity_s, epoch")
    if rows is not None:
        for symbol, granularity, stamp in rows:
            try:
                granularity = int(granularity)
            except (TypeError, ValueError):
                continue
            if granularity <= 0:
                continue
            thresholds = limits.get("candles", {}) if isinstance(limits, dict) else {}
            threshold = thresholds.get(granularity, thresholds.get(str(granularity), max(300, 2 * granularity))) if isinstance(thresholds, dict) else max(300, 2 * granularity)
            if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or threshold < 0:
                threshold = max(300, 2 * granularity)
            add("deriv_candles", f"{symbol}:{granularity}", stamp, float(threshold))

    for source in seen_sources:
        streams.pop((source, source), None)

    queued = 0
    for (source, target), record in streams.items():
        label = SOURCE_LABELS.get(source, source)
        if source == "deriv_candles":
            try:
                granularity = int(target.rsplit(":", 1)[-1])
            except ValueError:
                granularity = 0
            thresholds = limits.get("candles", {}) if isinstance(limits, dict) else {}
            threshold = (thresholds.get(granularity, thresholds.get(str(granularity), max(300, 2 * granularity)))
                         if isinstance(thresholds, dict) and granularity else 300)
        else:
            threshold = _limit(limits, source, known.get(source, 300))
        if record is None:
            text = f"Não há registro recente do coletor {label} [{target}] (limiar {_format_age(threshold)})."
        else:
            age = now - record[0]
            if age <= record[1]:
                continue
            text = f"Dados do coletor {label} [{target}] estão velhos: idade {_format_age(age)} (limiar {_format_age(record[1])})."
        queued += bool(await enqueue_deduplicated(
            conn, queue, text, alert_type="collector_health", target=target,
            window_s=DEDUP_WINDOW_S, now=now))
    return int(queued)


def _format_age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}h"
    if seconds >= 60:
        return f"{seconds // 60}min"
    return f"{seconds}s"
