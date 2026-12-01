"""Health monitoring de coletores com config externalizado e saída JSON."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import jsonschema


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
    config_path = "engine/data/collector_health.config.json"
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
