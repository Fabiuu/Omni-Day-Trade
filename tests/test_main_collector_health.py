"""Testes para o módulo collector_health principal com config externo."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from engine.collector_health import check_collector_health, _load_and_validate_config, _get_collector_thresholds


class TestMainCollectorHealth(unittest.TestCase):
    """Testes para o módulo principal de collector_health."""
    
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
    
    def test_load_valid_config(self):
        """Testa carregamento de config válido."""
        config = _load_and_validate_config(str(self.config_path))
        self.assertIn("collectors", config)
        self.assertIn("rss_sentiment", config["collectors"])
    
    def test_load_nonexistent_config(self):
        """Testa carregamento de config inexistente (fail-closed)."""
        config = _load_and_validate_config(str(Path(self.temp_dir) / "nonexistent.json"))
        self.assertEqual(config, {"collectors": {}})
    
    def test_load_invalid_config_json(self):
        """Testa carregamento de config JSON inválido (fail-closed)."""
        invalid_path = Path(self.temp_dir) / "invalid.json"
        with open(invalid_path, 'w') as f:
            f.write("invalid json {")
        
        config = _load_and_validate_config(str(invalid_path))
        self.assertEqual(config, {"collectors": {}})
    
    def test_get_collector_thresholds(self):
        """Testa obtenção de limiares para coletores."""
        config = {
            "collectors": {
                "rss_sentiment": {
                    "degraded_threshold_s": 1800,
                    "stopped_threshold_s": 3600
                }
            }
        }
        
        degraded, stopped = _get_collector_thresholds(config, "rss_sentiment")
        self.assertEqual(degraded, 1800)
        self.assertEqual(stopped, 3600)
    
    def test_get_collector_thresholds_fallback(self):
        """Testa fallback para padrões quando coletor não está no config."""
        config = {"collectors": {}}
        
        degraded, stopped = _get_collector_thresholds(config, "unknown_collector")
        self.assertEqual(degraded, 3600)  # Padrão
        self.assertEqual(stopped, 7200)  # Padrão
    
    def test_check_collector_health_with_config(self):
        """Testa check_collector_health com config externo."""
        # Mock da conexão e fila
        mock_conn = MagicMock()
        mock_queue = MagicMock()
        
        # Mock de dados no banco
        mock_conn.execute.return_value.fetchall.return_value = []
        
        # Teste básico - deve funcionar sem erros
        result = check_collector_health(
            mock_conn, 
            config_path=str(self.config_path),
            queue=mock_queue
        )
        
        # Deve retornar 0 (sem alertas enfileirados) e não lançar exceção
        self.assertEqual(result, 0)
    
    def test_check_collector_health_without_config(self):
        """Testa check_collector_health sem config externo (compatibilidade)."""
        # Mock da conexão e fila
        mock_conn = MagicMock()
        mock_queue = MagicMock()
        
        # Mock de dados no banco
        mock_conn.execute.return_value.fetchall.return_value = []
        
        # Teste sem config - deve funcionar com padrões
        result = check_collector_health(
            mock_conn,
            queue=mock_queue
        )
        
        # Deve retornar 0 (sem alertas enfileirados) e não lançar exceção
        self.assertEqual(result, 0)


if __name__ == '__main__':
    unittest.main()
