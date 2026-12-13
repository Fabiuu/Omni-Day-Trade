"""Testes para monitor de saúde de coletores."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


from engine.collector_health import CollectorHealthMonitor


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
                "rss_sentiment": {
                    "name": "rss_sentiment",
                    "degraded_threshold_s": 3600,
                    "stopped_threshold_s": 7200,
                    "description": "Coletor de sentimento RSS"
                },
                "economic_calendar": {
                    "name": "economic_calendar",
                    "degraded_threshold_s": 172800,
                    "stopped_threshold_s": 259200,
                    "description": "Coletor de calendário econômico"
                },
                "deriv_ticks": {
                    "name": "deriv_ticks",
                    "degraded_threshold_s": 600,
                    "stopped_threshold_s": 1800,
                    "description": "Coletor de ticks Deriv"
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
        monitor = CollectorHealthMonitor(str(self.config_path), db_path=str(Path(self.temp_dir) / "test.db"))
        
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        fresh_time = current_time - dt.timedelta(minutes=30)  # 30 minutos atrás
        
        with patch.object(monitor, '_get_latest_timestamp', return_value=fresh_time), \
             patch('engine.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]  # rss_sentiment
            self.assertEqual(collector["status"], "ok")
    
    def test_collector_status_degraded(self):
        """Testa status 'degraded' quando dados estão velhos."""
        monitor = CollectorHealthMonitor(str(self.config_path), db_path=str(Path(self.temp_dir) / "test.db"))
        
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        old_time = current_time - dt.timedelta(hours=2)  # 2 horas atrás
        
        with patch.object(monitor, '_get_latest_timestamp', return_value=old_time), \
             patch('engine.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]  # rss_sentiment
            self.assertEqual(collector["status"], "degraded")
    
    def test_collector_status_stopped(self):
        """Testa status 'stopped' quando não há dados."""
        monitor = CollectorHealthMonitor(str(self.config_path), db_path=str(Path(self.temp_dir) / "test.db"))
        
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        
        with patch.object(monitor, '_get_latest_timestamp', return_value=None), \
             patch('engine.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]  # rss_sentiment
            self.assertEqual(collector["status"], "stopped")
    
    def test_collector_status_stopped_velho(self):
        """Testa status 'stopped' quando dados estão muito velhos."""
        monitor = CollectorHealthMonitor(str(self.config_path), db_path=str(Path(self.temp_dir) / "test.db"))
        
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        very_old_time = current_time - dt.timedelta(hours=3)  # 3 horas atrás, > limiar degradado
        
        with patch.object(monitor, '_get_latest_timestamp', return_value=very_old_time), \
             patch('engine.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]  # rss_sentiment
            self.assertEqual(collector["status"], "stopped")
    
    def test_config_invalido_fechado(self):
        """Testa que config inválido falha fechado (fail-closed)."""
        invalid_config_path = Path(self.temp_dir) / "invalid_config.json"
        
        # Config inválido (falta campos obrigatórios)
        invalid_config_data = {
            "schema_version": "1.0",
            "collectors": {
                "test_collector": {
                    "name": "test_collector"
                    # falta degraded_threshold_s e stopped_threshold_s
                }
            }
        }
        
        with open(invalid_config_path, 'w') as f:
            import json
            json.dump(invalid_config_data, f)
        
        # Deve lançar exceção - fail-closed
        with self.assertRaises(ValueError):
            CollectorHealthMonitor(str(invalid_config_path))
    
    def test_relogio_injetado(self):
        """Testa comportamento com relógio injetado."""
        monitor = CollectorHealthMonitor(str(self.config_path), db_path=str(Path(self.temp_dir) / "test.db"))
        
        # Injeta relógio específico
        frozen_time = dt.datetime(2024, 1, 1, 12, 0, 0, tzinfo=dt.timezone.utc)
        
        with patch.object(monitor, '_get_latest_timestamp', 
                         return_value=frozen_time - dt.timedelta(hours=1)), \
             patch('engine.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = frozen_time
            
            report = monitor.check_collectors_health()
            collector = report["collectors"][0]  # rss_sentiment
            # Dados de 1 hora atrás, limiar degradado = 1 hora, então deve ser ok
            self.assertEqual(collector["status"], "ok")
    
    def test_multiplos_coletores(self):
        """Testa health de múltiplos coletores simultaneamente."""
        monitor = CollectorHealthMonitor(str(self.config_path), db_path=str(Path(self.temp_dir) / "test.db"))
        
        # Mock diferentes timestamps para diferentes coletores
        current_time = dt.datetime(2024, 1, 1, 13, 0, 0, tzinfo=dt.timezone.utc)
        
        timestamps = {
            "rss_sentiment": current_time - dt.timedelta(minutes=30),  # ok
            "economic_calendar": current_time - dt.timedelta(hours=49),  # degradado (>48h)
            "deriv_ticks": None  # stopped
        }
        
        def mock_get_timestamp(conn, collector):
            return timestamps.get(collector)
        
        with patch.object(monitor, '_get_latest_timestamp', side_effect=mock_get_timestamp), \
             patch('engine.collector_health.dt') as mock_dt:
            mock_dt.datetime.now.return_value = current_time
            
            report = monitor.check_collectors_health()
            
            # Verifica status de cada coletor
            collector_statuses = {c["name"]: c["status"] for c in report["collectors"]}
            
            self.assertEqual(collector_statuses["rss_sentiment"], "ok")
            self.assertEqual(collector_statuses["economic_calendar"], "degraded")
            self.assertEqual(collector_statuses["deriv_ticks"], "stopped")


if __name__ == '__main__':
    unittest.main()
