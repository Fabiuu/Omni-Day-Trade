"""Testes para collector_health.py com config externo."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

from engine.collector_health import _load_external_config


class TestCollectorHealthConfig(unittest.TestCase):
    """Testes para collector_health com config externo."""
    
    def setUp(self):
        """Configura ambiente de teste."""
        self.temp_dir = tempfile.mkdtemp()
        self.config_path = Path(self.temp_dir) / "collector_health.json"
        
        # Config de teste com valores diferentes dos defaults
        self.config_data = {
            "rss_sentiment": 3600,  # diferente do default (7200)
            "economic_calendar": 43200,  # diferente do default (86400)
            "deriv_ticks": 600  # diferente do default (300)
        }
        
        with open(self.config_path, 'w') as f:
            json.dump(self.config_data, f)
    
    def tearDown(self):
        """Limpa ambiente de teste."""
        import shutil
        shutil.rmtree(self.temp_dir)
    
    def test_load_external_config_com_arquivo(self):
        """Testa que o config externo é carregado quando arquivo existe."""
        # Mock do caminho do config
        with patch('engine.collector_health.os.path.join') as mock_join, \
             patch('engine.collector_health.os.path.exists') as mock_exists, \
             patch('builtins.open') as mock_open, \
             patch('json.load') as mock_json_load:
            
            mock_join.return_value = str(self.config_path)
            mock_exists.return_value = True
            mock_json_load.return_value = self.config_data
            
            result = _load_external_config()
            
            # Verifica que os valores do config externo são usados
            self.assertEqual(result["rss_sentiment"], 3600)
            self.assertEqual(result["economic_calendar"], 43200)
            self.assertEqual(result["deriv_ticks"], 600)
    
    def test_load_external_config_sem_arquivo(self):
        """Testa fallback para DEFAULT_LIMITS quando arquivo não existe."""
        # Mock do caminho do config que não existe
        with patch('engine.collector_health.os.path.join') as mock_join, \
             patch('engine.collector_health.os.path.exists') as mock_exists:
            
            mock_join.return_value = str(self.config_path)
            mock_exists.return_value = False
            
            result = _load_external_config()
            
            # Verifica que os defaults são usados
            self.assertEqual(result["rss_sentiment"], 7200)
            self.assertEqual(result["economic_calendar"], 86400)
            self.assertEqual(result["deriv_ticks"], 300)
    
    def test_load_external_config_com_json_invalido(self):
        """Testa fallback quando JSON é inválido."""
        # Mock do caminho do config
        with patch('engine.collector_health.os.path.join') as mock_join, \
             patch('engine.collector_health.os.path.exists') as mock_exists, \
             patch('builtins.open') as mock_open, \
             patch('json.load') as mock_json_load:
            
            mock_join.return_value = str(self.config_path)
            mock_exists.return_value = True
            mock_json_load.side_effect = json.JSONDecodeError("Invalid JSON", "", 0)
            
            result = _load_external_config()
            
            # Deve fallback para DEFAULT_LIMITS
            self.assertEqual(result["rss_sentiment"], 7200)
            self.assertEqual(result["economic_calendar"], 86400)
            self.assertEqual(result["deriv_ticks"], 300)
    
    def test_load_external_config_com_erro_io(self):
        """Testa fallback quando há erro de IO."""
        # Mock do caminho do config
        with patch('engine.collector_health.os.path.join') as mock_join, \
             patch('engine.collector_health.os.path.exists') as mock_exists, \
             patch('builtins.open') as mock_open:
            
            mock_join.return_value = str(self.config_path)
            mock_exists.return_value = True
            mock_open.side_effect = IOError("File not accessible")
            
            result = _load_external_config()
            
            # Deve fallback para DEFAULT_LIMITS
            self.assertEqual(result["rss_sentiment"], 7200)
            self.assertEqual(result["economic_calendar"], 86400)
            self.assertEqual(result["deriv_ticks"], 300)
    
    @patch('engine.collector_health._load_external_config')
    def test_check_collector_health_usa_config_externo(self, mock_load_config):
        """Testa que check_collector_health chama _load_external_config quando limits=None."""
        from engine.collector_health import check_collector_health
        import asyncio
        
        # Mock do carregamento de config
        mock_load_config.return_value = {
            "rss_sentiment": 3600,
            "economic_calendar": 43200,
            "deriv_ticks": 600
        }
        
        # Mock das dependências
        mock_conn = MagicMock()
        mock_rows = MagicMock()
        mock_rows.return_value = None
        mock_enqueue = AsyncMock()
        mock_enqueue.return_value = True
        
        # Patches temporários
        with patch('engine.collector_health._rows', mock_rows), \
             patch('engine.collector_health.time') as mock_time, \
             patch('engine.collector_health.enqueue_deduplicated', mock_enqueue), \
             patch('engine.collector_health._default_queue', None):
            
            mock_time.time.return_value = 1700000000.0
            
            # Chama a função
            async def test_async():
                return await check_collector_health(mock_conn)
            
            result = asyncio.run(test_async())
            
            # Verifica que o config externo foi carregado
            mock_load_config.assert_called_once()
    
    @patch('engine.collector_health._load_external_config')
    def test_check_collector_health_ignora_config_com_limits(self, mock_load_config):
        """Testa que check_collector_health não carrega config quando limits é fornecido."""
        from engine.collector_health import check_collector_health
        import asyncio
        
        # Mock das dependências
        mock_conn = MagicMock()
        mock_rows = MagicMock()
        mock_rows.return_value = None
        mock_enqueue = AsyncMock()
        mock_enqueue.return_value = True
        
        # Patches temporários
        with patch('engine.collector_health._rows', mock_rows), \
             patch('engine.collector_health.time') as mock_time, \
             patch('engine.collector_health.enqueue_deduplicated', mock_enqueue), \
             patch('engine.collector_health._default_queue', None):
            
            mock_time.time.return_value = 1700000000.0
            
            # Chama a função com limits explícito
            explicit_limits = {"rss_sentiment": 1800}
            
            async def test_async():
                return await check_collector_health(mock_conn, limits=explicit_limits)
            
            result = asyncio.run(test_async())
            
            # Verifica que o config externo NÃO foi carregado
            mock_load_config.assert_not_called()


if __name__ == '__main__':
    unittest.main()
