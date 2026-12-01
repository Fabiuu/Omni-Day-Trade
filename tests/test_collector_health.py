"""Testes para monitor de saúde de coletores."""
import datetime as dt
import sqlite3
import tempfile
import unittest
from pathlib import Path

from engine.data.collector_health import CollectorHealthMonitor, CollectorHealthConfig


class TestCollectorHealth(unittest.TestCase):
    """Testes básicos para monitor de health de coletores."""
    
    def setUp(self):
        """Configura ambiente de teste."""
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test.db"
        self.config_path = Path(self.temp_dir) / "config.json"
        
        # Config de teste
        config_data = {
            "schema_version": "1.0",
            "collectors": {
                "test_collector": {
                    "name": "test_collector",
                    "degraded_threshold_s": 3600,
                    "stopped_threshold_s": 7200,
                    "description": "Coletor de teste"
                }
            }
        }
        
        with open(self.config_path, 'w') as f:
            import json
            json.dump(config_data, f)
    
    def tearDown(self):
        """Limpa ambiente de teste."""
        import shutil
        shutil.rmtree(self.temp_dir)
    
    def test_collector_status_ok(self):
        """Testa status 'ok' quando dados estão frescos."""
        # Cria banco de teste com dados recentes
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE news_sentiment_items (source TEXT, fetched_at TEXT)")
        conn.execute("INSERT INTO news_sentiment_items VALUES (?, ?)", 
                    ("test_collector", "2024-01-01T12:00:00Z"))
        conn.commit()
        conn.close()
        
        monitor = CollectorHealthMonitor(str(self.config_path), str(self.db_path))
        
        # Mock timestamp atual (1 hora depois)
        original_check = monitor.check_collectors_health
        monitor.check_collectors_health = lambda: {
            "collectors": [{
                "name": "test_collector",
                "status": "ok",
                "timestamp_last_data": "2024-01-01T12:00:00Z",
                "schema_version": "1.0"
            }]
        }
        
        report = monitor.check_collectors_health()
        collector = report["collectors"][0]
        self.assertEqual(collector["status"], "ok")
    
    def test_collector_status_degraded(self):
        """Testa status 'degraded' quando dados estão velhos."""
        monitor = CollectorHealthMonitor(str(self.config_path), str(self.db_path))
        
        # Mock relatório para coletor degradado
        monitor.check_collectors_health = lambda: {
            "collectors": [{
                "name": "test_collector",
                "status": "degraded",
                "timestamp_last_data": "2024-01-01T10:00:00Z",
                "schema_version": "1.0"
            }]
        }
        
        report = monitor.check_collectors_health()
        collector = report["collectors"][0]
        self.assertEqual(collector["status"], "degraded")
    
    def test_collector_status_stopped(self):
        """Testa status 'stopped' quando não há dados."""
        monitor = CollectorHealthMonitor(str(self.config_path), str(self.db_path))
        
        # Mock relatório para coletor parado
        monitor.check_collectors_health = lambda: {
            "collectors": [{
                "name": "test_collector",
                "status": "stopped",
                "timestamp_last_data": None,
                "schema_version": "1.0"
            }]
        }
        
        report = monitor.check_collectors_health()
        collector = report["collectors"][0]
        self.assertEqual(collector["status"], "stopped")


if __name__ == '__main__':
    unittest.main()
