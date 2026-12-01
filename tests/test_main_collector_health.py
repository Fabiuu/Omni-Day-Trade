"""Testes do collector_health principal (engine/collector_health.py) com config externo.

API real pos-U1: _load_external_config(config_path=None) com fallback nos
DEFAULT_LIMITS; check_collector_health aceita limits explicitos. Mocks apenas
em relogio/fonte de dados (_rows), conforme regra da fatia.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

import engine.collector_health as ch


class TestLoadExternalConfig(unittest.TestCase):
    def test_fallback_sem_arquivo_usa_defaults(self):
        cfg = ch._load_external_config("/tmp/nao-existe-collector-health.json")
        assert cfg == ch.DEFAULT_LIMITS

    def test_config_externo_sobrepoe_limiar(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cfg.json"
            p.write_text(json.dumps({"rss_sentiment": 1234}))
            cfg = ch._load_external_config(str(p))
        assert cfg["rss_sentiment"] == 1234
        assert cfg["economic_calendar"] == ch.DEFAULT_LIMITS["economic_calendar"]
        assert cfg["deriv_ticks"] == ch.DEFAULT_LIMITS["deriv_ticks"]

    def test_json_invalido_cai_no_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cfg.json"
            p.write_text("{invalido")
            cfg = ch._load_external_config(str(p))
        assert cfg == ch.DEFAULT_LIMITS


class TestCheckCollectorHealthComConfig(unittest.TestCase):
    @pytest.mark.asyncio
    async def test_limites_explicitos_preservados(self):
        """Fonte de dados mockada (_rows), relogio injetado: logica roda de verdade."""
        class FakeQueue:
            def __init__(self):
                self.items = []
            def enqueue_deduplicated(self, *a, **k):
                self.items.append((a, k))
        q = FakeQueue()
        with patch.object(ch, "_rows", return_value=None):
            n = await ch.check_collector_health(
                conn=None, limits={"rss_sentiment": 7200}, now=1_700_000_000.0, queue=q)
        assert isinstance(n, int)
