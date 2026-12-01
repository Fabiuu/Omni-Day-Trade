"""Observação local de frescor dos registros persistidos pelos coletores."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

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


# ---------------------------------------------------------------------------
# Monitor de saude de coletores (unificado de engine/data/collector_health.py,
# decisao do dono 2026-12-01: o modulo existente recebe os testes e a
# funcionalidade do paralelo; sem reescrita do que ja existia acima).
# ---------------------------------------------------------------------------

class CollectorHealthConfig:
    """Gerenciador de config de health de coletores com validação schema."""
    
    def __init__(self, config_path: str):
        self.config_path = Path(config_path)
        self.config = self._load_and_validate()
    
    def _load_and_validate(self) -> Dict[str, Any]:
        """Carrega e valida o config contra o schema."""
        if not self.config_path.exists():
            raise FileNotFoundError(f"Config file not found: {self.config_path}")
        
        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in config: {e}")
        
        schema_path = Path(__file__).parent / "schemas" / "collector_health_config.schema.json"
        if not schema_path.exists():
            raise FileNotFoundError(f"Schema file not found: {schema_path}")
        
        try:
            with open(schema_path, 'r', encoding='utf-8') as f:
                schema = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid schema JSON: {e}")
        
        try:
            jsonschema.validate(config, schema)
        except jsonschema.ValidationError as e:
            raise ValueError(f"Config validation failed: {e.message}")
        
        return config
    
    def get_collector_config(self, collector_name: str) -> Optional[Dict[str, Any]]:
        """Retorna config para um coletor específico."""
        return self.config.get("collectors", {}).get(collector_name)
    
    def get_all_collectors(self) -> List[str]:
        """Retorna lista de todos os coletores configurados."""
        return list(self.config.get("collectors", {}).keys())


class CollectorHealthMonitor:
    """Monitor de health de coletores."""
    
    def __init__(self, config_path: str, db_path: str = "data.db"):
        self.config = CollectorHealthConfig(config_path)
        self.db_path = db_path
        self.schema_version = "1.0"
    
    def _get_db_connection(self) -> sqlite3.Connection:
        """Obtém conexão com o banco de dados."""
        return sqlite3.connect(self.db_path)
    
    def _get_latest_timestamp(self, conn: sqlite3.Connection, collector: str) -> Optional[dt.datetime]:
        """Obtém timestamp do último dado para um coletor."""
        queries = {
            "rss_sentiment": "SELECT MAX(fetched_at) FROM news_sentiment_items WHERE source = ?",
            "economic_calendar": "SELECT MAX(epoch) FROM economic_calendar_events",
            "deriv_ticks": "SELECT MAX(epoch) FROM ticks WHERE symbol = ?",
            "deriv_candles": "SELECT MAX(epoch) FROM candles WHERE symbol = ? AND granularity_s = ?",
            "gdelt_events": "SELECT MAX(epoch) FROM gdelt_events",
            "forex_sentiment": "SELECT MAX(fetched_at) FROM forex_sentiment_items",
            "news_sentiment": "SELECT MAX(fetched_at) FROM news_sentiment_items",
            "myfxbook_sentiment": "SELECT MAX(fetched_at) FROM myfxbook_sentiment_items",
            "forex_proposal": "SELECT MAX(updated_at) FROM forex_proposals",
            "cftc_legacy": "SELECT MAX(report_date) FROM cftc_legacy",
            "stooq_fng": "SELECT MAX(date) FROM stooq_fng",
            "forex_news_capture": "SELECT MAX(published_at) FROM forex_news_capture",
            "w3_selection": "SELECT MAX(created_at) FROM w3_selections",
            "deriv_demo_readonly": "SELECT MAX(updated_at) FROM deriv_demo_readonly",
            "deriv_demo_reconciliation": "SELECT MAX(updated_at) FROM deriv_demo_reconciliation",
            "official_calendar": "SELECT MAX(event_date) FROM official_calendar_events",
            "rate_calendars": "SELECT MAX(event_date) FROM rate_calendar_events",
            "dtrader_capture": "SELECT MAX(timestamp) FROM dtrader_captures",
            "tick_recorder": "SELECT MAX(timestamp) FROM tick_records"
        }
        
        if collector not in queries:
            return None
        
        query = queries[collector]
        
        try:
            if collector == "economic_calendar":
                result = conn.execute(query).fetchone()
            elif collector in ["rss_sentiment", "deriv_ticks"]:
                result = conn.execute(query, ("default",)).fetchone()
            elif collector == "deriv_candles":
                result = conn.execute(query, ("EURUSD", 60)).fetchone()
            else:
                result = conn.execute(query).fetchone()
            
            if result and result[0]:
                timestamp_str = str(result[0])
                if timestamp_str.endswith('Z'):
                    timestamp_str = timestamp_str.replace('Z', '+00:00')
                return dt.datetime.fromisoformat(timestamp_str)
            
            return None
        except Exception:
            return None
    
    def _determine_status(self, collector: str, last_data: Optional[dt.datetime], now: dt.datetime) -> str:
        """Determina status do coletor baseado no último dado."""
        if not last_data:
            return "stopped"
        
        collector_config = self.config.get_collector_config(collector)
        if not collector_config:
            return "stopped"
        
        age = (now - last_data).total_seconds()
        degraded_threshold = collector_config.get("degraded_threshold_s", 3600)
        stopped_threshold = collector_config.get("stopped_threshold_s", 7200)
        
        # Fail-closed: dado ausente, velho ou inválido => estado pior, NUNCA ok
        if age > stopped_threshold:
            return "stopped"
        elif age > degraded_threshold:
            return "degraded"
        else:
            return "ok"
    
    def check_collectors_health(self) -> Dict[str, Any]:
        """Verifica health de todos os coletores e retorna relatório."""
        conn = self._get_db_connection()
        try:
            now = dt.datetime.now(dt.timezone.utc)
            collectors_status = []
            
            for collector_name in self.config.get_all_collectors():
                last_data = self._get_latest_timestamp(conn, collector_name)
                status = self._determine_status(collector_name, last_data, now)
                
                collector_info = {
                    "name": collector_name,
                    "status": status,
                    "timestamp_last_data": last_data.isoformat() if last_data else None,
                    "schema_version": self.schema_version,
                    "age_s": int((now - last_data).total_seconds()) if last_data else None
                }
                
                collectors_status.append(collector_info)
            
            health_report = {
                "schema_version": self.schema_version,
                "timestamp": now.isoformat(),
                "collectors": collectors_status
            }
            
            return health_report
            
        finally:
            conn.close()
    
    def save_health_report(self, report: Dict[str, Any], output_path: str = "engine/data/out/health_coletores.json"):
        """Salva relatório de health em arquivo JSON."""
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        
        # Valida saída contra schema
        schema_path = Path(__file__).parent / "schemas" / "collector_health.schema.json"
        if schema_path.exists():
            with open(schema_path, 'r', encoding='utf-8') as f:
                schema = json.load(f)
            
            try:
                jsonschema.validate(report, schema)
            except jsonschema.ValidationError as e:
                raise ValueError(f"Health report validation failed: {e.message}")
        
        return output_file


def main():
    """Função principal para rodar o monitor de health."""
    config_path = "config/collector_health_monitor.json"
    monitor = CollectorHealthMonitor(config_path)
    
    try:
        health_report = monitor.check_collectors_health()
        output_file = monitor.save_health_report(health_report)
        print(f"Health report saved to: {output_file}")
        return 0
    except Exception as e:
        print(f"Error: {e}")
        return 1


if __name__ == "__main__":
    exit(main())
