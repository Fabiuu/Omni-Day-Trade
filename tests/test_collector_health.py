"""Testes para monitor de saúde de coletores."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from engine.data.collector_health import CollectorHealthMonitor, CollectorHealthConfig


class TestCollectorHealth(unittest.TestCase):
    """Testes para monitor de health de coletores."""
    
    def setUp(self):
        """Configura ambiente de teste."""
        self.temp_dir = tempfile.mkdtemp()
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
        monitor = CollectorHealthMonitor(str(self.config_path))
        
        # Mock do método _get_latest_timestamp
        fresh_time = dt.datetime(2024, 1, 1, 12, 0, 0, tzinfo=dt.timezone.utc)
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        
        with patch.object(monitor, '_get_latest_timestamp', return_value=fresh_time), \
             patch('engine.data.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]
            self.assertEqual(collector["status"], "ok")
    
    def test_collector_status_degraded(self):
        """Testa status 'degraded' quando dados estão velhos."""
        monitor = CollectorHealthMonitor(str(self.config_path))
        
        # Mock do método _get_latest_timestamp (dados de 2 horas atrás)
        old_time = dt.datetime(2024, 1, 1, 11, 0, 0, tzinfo=dt.timezone.utc)
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        
        with patch.object(monitor, '_get_latest_timestamp', return_value=old_time), \
             patch('engine.data.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]
            self.assertEqual(collector["status"], "degraded")
    
    def test_collector_status_stopped(self):
        """Testa status 'stopped' quando não há dados."""
        monitor = CollectorHealthMonitor(str(self.config_path))
        
        # Mock do método _get_latest_timestamp (sem dados)
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        
        with patch.object(monitor, '_get_latest_timestamp', return_value=None), \
             patch('engine.data.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]
            self.assertEqual(collector["status"], "stopped")


if __name__ == '__main__':
    unittest.main()
