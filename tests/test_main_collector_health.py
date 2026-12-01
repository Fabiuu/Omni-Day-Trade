"""Testes do collector_health principal (engine/collector_health.py) com config externo.

Contrato U1/U2: arquivo AUSENTE = DEFAULT_LIMITS (silencioso); arquivo PRESENTE
invalido (JSON quebrado ou fora do schema) = FAIL-CLOSED: ValueError claro +
alerta na fila (alert_type collector_health_config). Mocks apenas em relogio e
fonte de dados; a logica ok/degradado/parado roda de verdade.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

import engine.collector_health as ch


def _escreve(tmp, texto):
    p = Path(tmp) / "cfg.json"
    p.write_text(texto)
    return str(p)


class TestLoadExternalConfig(unittest.TestCase):
    def test_ausente_usa_defaults(self):
        cfg = ch._load_external_config("/tmp/nao-existe-collector-health.json")
        assert cfg == ch.DEFAULT_LIMITS

    def test_config_externo_sobrepoe_limiar(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = ch._load_external_config(_escreve(d, json.dumps({"rss_sentiment": 1234})))
        assert cfg["rss_sentiment"] == 1234
        assert cfg["economic_calendar"] == ch.DEFAULT_LIMITS["economic_calendar"]
        assert cfg["deriv_ticks"] == ch.DEFAULT_LIMITS["deriv_ticks"]

    def test_json_quebrado_falha_alto(self):
        with tempfile.TemporaryDirectory() as d:
            with pytest.raises(ValueError, match="config invalido"):
                ch._load_external_config(_escreve(d, "{invalido"))

    def test_schema_invalido_falha_alto(self):
        with tempfile.TemporaryDirectory() as d:
            with pytest.raises(ValueError, match="fora do schema"):
                ch._load_external_config(_escreve(d, json.dumps({"rss_sentiment": -5})))
        with tempfile.TemporaryDirectory() as d:
            with pytest.raises(ValueError, match="fora do schema"):
                ch._load_external_config(_escreve(d, json.dumps({"rss_sentiment": "alto"})))


class TestCheckCollectorHealthFailClosed(unittest.TestCase):
    @pytest.mark.asyncio
    async def test_config_invalido_alerta_e_interrompe(self):
        """Config presente mas invalido: alerta na fila e NAO segue em silencio."""
        enqueue = AsyncMock(return_value=True)
        with patch.object(ch, "_load_external_config",
                          side_effect=ValueError("collector_health config invalido: x")), \
             patch.object(ch, "enqueue_deduplicated", enqueue), \
             patch.object(ch, "_rows", return_value=None):
            with pytest.raises(ValueError, match="config invalido"):
                await ch.check_collector_health(conn=None, limits=None,
                                                now=1_700_000_000.0, queue=None)
        assert enqueue.await_count == 1
        kwargs = enqueue.await_args.kwargs
        assert kwargs["alert_type"] == "collector_health_config"
        assert kwargs["target"] == "config"

    @pytest.mark.asyncio
    async def test_limites_explicitos_preservados(self):
        """Fonte de dados mockada (_rows), relogio injetado: logica roda de verdade."""
        with patch.object(ch, "_rows", return_value=None):
            n = await ch.check_collector_health(
                conn=None, limits={"rss_sentiment": 7200}, now=1_700_000_000.0, queue=None)
        assert isinstance(n, int)
