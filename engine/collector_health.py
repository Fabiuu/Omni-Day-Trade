"""Observação local de frescor dos registros persistidos pelos coletores."""
from __future__ import annotations

import json
import datetime as dt
import jsonschema
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Optional

from engine.alerts import AlertQueue, _default_queue, enqueue_deduplicated

DEFAULT_LIMITS = {
    # Valores padrão para fallback quando config não está disponível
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


def _load_and_validate_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Carrega e valida config externo contra schema."""
    if config_path is None:
        # Se não houver config externo, usar valores padrão
        return {"collectors": {}}
    
    config_file = Path(config_path)
    if not config_file.exists():
        # Fail-closed: config inexistente => usar padrões (não falhar)
        return {"collectors": {}}
    
    try:
        with open(config_file, 'r', encoding='utf-8') as f:
            config = json.load(f)
    except (json.JSONDecodeError, IOError):
        # Fail-closed: config inválido => usar padrões
        return {"collectors": {}}
    
    # Valida contra schema se schema existir
    schema_path = Path(__file__).parent / "data" / "schemas" / "collector_health_config.schema.json"
    if schema_path.exists():
        try:
            with open(schema_path, 'r', encoding='utf-8') as f:
                schema = json.load(f)
            
            jsonschema.validate(config, schema)
        except (jsonschema.ValidationError, json.JSONDecodeError, IOError):
            # Fail-closed: schema inválido ou config inválido => usar padrões
            return {"collectors": {}}
    
    return config


def _get_collector_thresholds(config: Dict[str, Any], collector: str) -> tuple[float, float]:
    """Obtém limiares de degradação e parada para um coletor."""
    collectors_config = config.get("collectors", {})
    collector_config = collectors_config.get(collector)
    
    if collector_config:
        degraded = collector_config.get("degraded_threshold_s")
        stopped = collector_config.get("stopped_threshold_s")
        
        if isinstance(degraded, (int, float)) and degraded >= 0:
            degraded_threshold = float(degraded)
        else:
            degraded_threshold = DEFAULT_LIMITS.get(collector, 3600)
            
        if isinstance(stopped, (int, float)) and stopped >= 0:
            stopped_threshold = float(stopped)
        else:
            stopped_threshold = DEFAULT_LIMITS.get(collector, 7200)
    else:
        degraded_threshold = DEFAULT_LIMITS.get(collector, 3600)
        stopped_threshold = DEFAULT_LIMITS.get(collector, 7200)
    
    return degraded_threshold, stopped_threshold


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


async def check_collector_health(conn, config_path: Optional[str] = None, limits=None, *, now=None, queue: AlertQueue | None = None) -> int:
    """Enfileira alertas de frescor; retorna a quantidade efetivamente enfileirada.
    
    Args:
        conn: Conexão com banco de dados
        config_path: Caminho para arquivo de config externo (opcional)
        limits: Limiares customizados (para compatibilidade)
        now: Timestamp atual (para testes)
        queue: Fila de alertas (para compatibilidade)
    """
    # Carrega config externo
    external_config = _load_and_validate_config(config_path)
    
    # Combina config externo com limiares passados (compatibilidade)
    if limits:
        combined_limits = {**external_config.get("collectors", {}), **limits}
    else:
        combined_limits = external_config.get("collectors", {})
    
    now = time.time() if now is None else float(now)
    queue = queue or _default_queue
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
                add(source, target, stamp, _limit(combined_limits, source, known[source]))
    rows = _rows(conn, "candles", "symbol, granularity_s, epoch")
    if rows is not None:
        for symbol, granularity, stamp in rows:
            try:
                granularity = int(granularity)
            except (TypeError, ValueError):
                continue
            if granularity <= 0:
                continue
            thresholds = combined_limits.get("candles", {}) if isinstance(combined_limits, dict) else {}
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
            thresholds = combined_limits.get("candles", {}) if isinstance(combined_limits, dict) else {}
            threshold = (thresholds.get(granularity, thresholds.get(str(granularity), max(300, 2 * granularity)))
                         if isinstance(thresholds, dict) and granularity else 300)
        else:
            # Usa limiares do config externo ou padrões
            degraded_threshold, stopped_threshold = _get_collector_thresholds(external_config, source)
            threshold = degraded_threshold  # Para alertas, usamos limiar de degradação
        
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
