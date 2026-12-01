"""Testes offline para coletores macro (BCB SGS, IBGE SIDRA, BLS v1).

Sem rede: usa fakes/http_client injetado. Verifica parsing, persistência, cache TTL.
"""
from __future__ import annotations

import asyncio
import sqlite3
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from engine.data.macro_collector import (
    BCBMacroCollector,
    IGBEMacroCollector,
    BLSMacroCollector,
    MacroCollectorFactory,
    run_bcb_macro_loop,
    run_ibge_macro_loop,
    run_bls_macro_loop,
)
from engine.data.source_registry import macro_feeds, get_source_by_id


class FakeHTTPClient:
    """Cliente HTTP falso para testes offline."""
    def __init__(self, responses: dict[str, list | dict]):
        self.responses = responses
        self.calls = []

    async def get(self, url, headers=None):
        self.calls.append(("GET", url, headers))
        if url in self.responses:
            resp = MagicMock()
            resp.json.return_value = self.responses[url]
            resp.raise_for_status.return_value = None
            resp.content = b"{}"
            return resp
        # Default empty response
        resp = MagicMock()
        resp.json.return_value = []
        resp.raise_for_status.return_value = None
        return resp

    async def post(self, url, json=None, headers=None):
        self.calls.append(("POST", url, headers, json))
        if url in self.responses:
            resp = MagicMock()
            resp.json.return_value = self.responses[url]
            resp.raise_for_status.return_value = None
            return resp
        resp = MagicMock()
        resp.json.return_value = {"status": "REQUEST_SUCCEEDED", "Results": {"series": []}}
        resp.raise_for_status.return_value = None
        return resp


@pytest.fixture
def temp_db():
    """Cria banco SQLite temporário em memória."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


@pytest.fixture
def fake_clock():
    """Relógio fixo para testes determinísticos."""
    return 1700000000.0  # 2023-11-14 fixo


# ===================== Testes BCB SGS =====================

def test_bcb_collector_parsing_and_persistence(temp_db, fake_clock):
    """BCB: parse JSON, normaliza data, persiste no SQLite."""
    # Fake response: série 11 (Selic) com datas DD/MM/YYYY
    fake_responses = {
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json": [
            {"data": "01/11/2023", "valor": "13.75"},
            {"data": "02/11/2023", "valor": "13.75"},
            {"data": "03/11/2023", "valor": "13.50"},
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = BCBMacroCollector(temp_db, http, series_codes=(11,), clock=fake_clock)

    result = asyncio.run(collector.refresh(force=True, last_n=100))

    assert len(result) == 3
    assert result[0]["series_code"] == 11
    assert result[0]["date"] == "2023-11-01"
    assert result[0]["value"] == 13.75
    assert result[0]["fetched_at"] == 1700000000

    # Verifica persistência
    rows = temp_db.execute("SELECT * FROM macro_bcb_snapshots ORDER BY date").fetchall()
    assert len(rows) == 3
    assert rows[0]["date"] == "2023-11-01"
    assert rows[0]["value"] == 13.75


def test_bcb_collector_cache_ttl(temp_db, fake_clock):
    """BCB: cache TTL evita nova requisição dentro do intervalo."""
    fake_responses = {
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json": [
            {"data": "01/11/2023", "valor": "13.75"},
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = BCBMacroCollector(temp_db, http, series_codes=(11,), ttl_s=3600, clock=fake_clock)

    # Primeira chamada
    r1 = asyncio.run(collector.refresh(force=True))
    assert len(http.calls) == 1

    # Segunda chamada dentro do TTL - não deve chamar HTTP
    r2 = asyncio.run(collector.refresh(force=False))
    assert len(http.calls) == 1  # ainda 1
    assert r1 == r2

    # Força refresh
    r3 = asyncio.run(collector.refresh(force=True))
    assert len(http.calls) == 2


def test_bcb_collector_multiple_series(temp_db, fake_clock):
    """BCB: coleta múltiplas séries (Selic, IPCA, CDI)."""
    fake_responses = {
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json": [
            {"data": "01/11/2023", "valor": "13.75"},
        ],
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.432/dados/ultimos/100?formato=json": [
            {"data": "01/11/2023", "valor": "4.62"},
        ],
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.21629/dados/ultimos/100?formato=json": [
            {"data": "01/11/2023", "valor": "13.65"},
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = BCBMacroCollector(temp_db, http, series_codes=(11, 432, 21629), clock=fake_clock)

    result = asyncio.run(collector.refresh(force=True))

    assert len(result) == 3
    codes = {r["series_code"] for r in result}
    assert codes == {11, 432, 21629}


def test_bcb_collector_latest_method(temp_db, fake_clock):
    """BCB: método latest() retorna últimos valores dentro da janela."""
    fake_responses = {
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json": [
            {"data": "01/10/2023", "valor": "13.25"},
            {"data": "01/11/2023", "valor": "13.75"},
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = BCBMacroCollector(temp_db, http, series_codes=(11,), clock=fake_clock)
    asyncio.run(collector.refresh(force=True))

    latest = collector.latest(11, fake_clock, max_age_days=30)
    assert len(latest) == 2
    # Mais recente primeiro
    assert latest[0]["date"] == "2023-11-01"
    assert latest[0]["value"] == 13.75


def test_bcb_collector_invalid_data_skipped(temp_db, fake_clock):
    """BCB: dados inválidos (valor não numérico, data malformada) são ignorados."""
    fake_responses = {
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json": [
            {"data": "01/11/2023", "valor": "13.75"},
            {"data": "invalido", "valor": "13.50"},
            {"data": "02/11/2023", "valor": "nao-numero"},
            {"valor": "13.00"},  # sem data
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = BCBMacroCollector(temp_db, http, series_codes=(11,), clock=fake_clock)

    result = asyncio.run(collector.refresh(force=True))

    # Apenas o primeiro item válido
    assert len(result) == 1
    assert result[0]["value"] == 13.75


# ===================== Testes IBGE SIDRA =====================

def test_ibge_collector_parsing_and_persistence(temp_db, fake_clock):
    """IBGE: parse JSON SIDRA, normaliza período YYYYMM -> YYYY-MM, persiste."""
    fake_responses = {
        "https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/last%2012/variaveis/63?localidades=N1[all]": [
            {
                "id": "1737",
                "variavel": "63",
                "localidade": "1",
                "resultados": [
                    {"periodo": "202311", "valor": "4.62"},
                    {"periodo": "202310", "valor": "4.58"},
                ],
            },
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = IGBEMacroCollector(temp_db, http, configs=((1737, 63, "IPCA"),), clock=fake_clock)

    result = asyncio.run(collector.refresh(force=True))

    assert len(result) == 2
    assert result[0]["agregado"] == 1737
    assert result[0]["variavel"] == 63
    assert max(r["periodo"] for r in result) == "2023-11"
    assert {r["periodo"]: r["valor"] for r in result}["2023-11"] == 4.62
    assert result[0]["localidade"] == "1"
    assert result[0]["descricao"] == "IPCA"

    # Verifica persistência
    rows = temp_db.execute("SELECT * FROM macro_ibge_snapshots ORDER BY periodo DESC").fetchall()
    assert len(rows) == 2
    assert rows[0]["periodo"] == "2023-11"
    assert rows[0]["valor"] == 4.62


def test_ibge_collector_cache_ttl(temp_db, fake_clock):
    """IBGE: cache TTL diário evita nova requisição."""
    fake_responses = {
        "https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/last%2012/variaveis/63?localidades=N1[all]": [
            {"id": "1737", "variavel": "63", "localidade": "1", "resultados": [{"periodo": "202311", "valor": "4.62"}]},
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = IGBEMacroCollector(temp_db, http, configs=((1737, 63, "IPCA"),), ttl_s=86400, clock=fake_clock)

    r1 = asyncio.run(collector.refresh(force=True))
    assert len(http.calls) == 1

    r2 = asyncio.run(collector.refresh(force=False))
    assert len(http.calls) == 1
    assert r1 == r2


def test_ibge_collector_latest_method(temp_db, fake_clock):
    """IBGE: latest() retorna últimos períodos."""
    fake_responses = {
        "https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/last%2012/variaveis/63?localidades=N1[all]": [
            {"id": "1737", "variavel": "63", "localidade": "1", "resultados": [
                {"periodo": "202301", "valor": "4.00"},
                {"periodo": "202311", "valor": "4.62"},
            ]},
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = IGBEMacroCollector(temp_db, http, configs=((1737, 63, "IPCA"),), clock=fake_clock)
    asyncio.run(collector.refresh(force=True))

    latest = collector.latest(1737, 63, fake_clock, max_periods=12)
    assert len(latest) == 2
    assert latest[0]["periodo"] == "2023-11"
    assert latest[0]["valor"] == 4.62


def test_ibge_collector_multiple_aggregates(temp_db, fake_clock):
    """IBGE: múltiplos agregados (IPCA, PIB)."""
    fake_responses = {
        "https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/last%2012/variaveis/63?localidades=N1[all]": [
            {"id": "1737", "variavel": "63", "localidade": "1", "resultados": [{"periodo": "202311", "valor": "4.62"}]},
        ],
        "https://servicodados.ibge.gov.br/api/v3/agregados/1384/periodos/last%2012/variaveis/93?localidades=N1[all]": [
            {"id": "1384", "variavel": "93", "localidade": "1", "resultados": [{"periodo": "20233", "valor": "2500.0"}]},
        ],
    }
    http = FakeHTTPClient(fake_responses)
    collector = IGBEMacroCollector(
        temp_db, http,
        configs=((1737, 63, "IPCA"), (1384, 93, "PIB")),
        clock=fake_clock
    )

    result = asyncio.run(collector.refresh(force=True))

    assert len(result) == 2
    agregados = {r["agregado"] for r in result}
    assert agregados == {1737, 1384}


# ===================== Testes BLS v1 =====================

def test_bls_collector_parsing_and_persistence(temp_db, fake_clock):
    """BLS: parse JSON v1, persiste séries (desemprego, payroll, CPI)."""
    fake_responses = {
        "https://api.bls.gov/publicAPI/v1/timeseries/data/": {
            "status": "REQUEST_SUCCEEDED",
            "Results": {
                "series": [
                    {
                        "seriesID": "LNS14000000",
                        "data": [
                            {"year": "2023", "period": "M11", "value": "3.9"},
                            {"year": "2023", "period": "M10", "value": "3.8"},
                        ],
                    },
                    {
                        "seriesID": "CES0000000001",
                        "data": [
                            {"year": "2023", "period": "M11", "value": "156000"},
                            {"year": "2023", "period": "M10", "value": "155800"},
                        ],
                    },
                ],
            },
        },
    }
    http = FakeHTTPClient(fake_responses)
    collector = BLSMacroCollector(temp_db, http, series_ids=("LNS14000000", "CES0000000001"), clock=fake_clock)

    result = asyncio.run(collector.refresh(force=True, years_back=2))

    assert len(result) == 4
    # Verifica primeira série
    unemp = [r for r in result if r["series_id"] == "LNS14000000"]
    assert len(unemp) == 2
    by_period = {r["period"]: r["value"] for r in unemp}
    assert by_period == {"M10": 3.8, "M11": 3.9}

    # Verifica persistência
    rows = temp_db.execute("SELECT * FROM macro_bls_snapshots ORDER BY series_id, year DESC, period DESC").fetchall()
    assert len(rows) == 4


def test_bls_collector_cache_ttl(temp_db, fake_clock):
    """BLS: cache TTL diário."""
    fake_responses = {
        "https://api.bls.gov/publicAPI/v1/timeseries/data/": {
            "status": "REQUEST_SUCCEEDED",
            "Results": {"series": [{"seriesID": "LNS14000000", "data": [{"year": "2023", "period": "M11", "value": "3.9"}]}]},
        },
    }
    http = FakeHTTPClient(fake_responses)
    collector = BLSMacroCollector(temp_db, http, series_ids=("LNS14000000",), ttl_s=86400, clock=fake_clock)

    r1 = asyncio.run(collector.refresh(force=True))
    assert len(http.calls) == 1

    r2 = asyncio.run(collector.refresh(force=False))
    assert len(http.calls) == 1
    assert r1 == r2


def test_bls_collector_latest_method(temp_db, fake_clock):
    """BLS: latest() retorna últimos períodos de uma série."""
    fake_responses = {
        "https://api.bls.gov/publicAPI/v1/timeseries/data/": {
            "status": "REQUEST_SUCCEEDED",
            "Results": {"series": [{"seriesID": "LNS14000000", "data": [
                {"year": "2022", "period": "M12", "value": "3.5"},
                {"year": "2023", "period": "M11", "value": "3.9"},
            ]}]},
        },
    }
    http = FakeHTTPClient(fake_responses)
    collector = BLSMacroCollector(temp_db, http, series_ids=("LNS14000000",), clock=fake_clock)
    asyncio.run(collector.refresh(force=True, years_back=2))

    latest = collector.latest("LNS14000000", fake_clock, max_periods=12)
    assert len(latest) == 2
    assert latest[0]["year"] == 2023
    assert latest[0]["period"] == "M11"
    assert latest[0]["value"] == 3.9


def test_bls_collector_error_handling(temp_db, fake_clock):
    """BLS: erro na API (status != REQUEST_SUCCEEDED) levanta exceção."""
    fake_responses = {
        "https://api.bls.gov/publicAPI/v1/timeseries/data/": {
            "status": "REQUEST_FAILED",
            "message": "Too many requests",
        },
    }
    http = FakeHTTPClient(fake_responses)
    collector = BLSMacroCollector(temp_db, http, series_ids=("LNS14000000",), clock=fake_clock)

    with pytest.raises(RuntimeError, match="BLS API v1"):
        asyncio.run(collector.refresh(force=True))


# ===================== Testes Factory =====================

def test_macro_factory_creates_collectors(temp_db):
    """Factory cria instâncias corretas de cada coletor."""
    http = FakeHTTPClient({})

    bcb = MacroCollectorFactory.create_bcb(temp_db, http, series_codes=(11,))
    assert isinstance(bcb, BCBMacroCollector)

    ibge = MacroCollectorFactory.create_ibge(temp_db, http, configs=((1737, 63, "IPCA"),))
    assert isinstance(ibge, IGBEMacroCollector)

    bls = MacroCollectorFactory.create_bls(temp_db, http, series_ids=("LNS14000000",))
    assert isinstance(bls, BLSMacroCollector)


# ===================== Testes Source Registry =====================

def test_macro_sources_registered():
    """Verifica que as 3 fontes macro estão registradas no source_registry."""
    feeds = macro_feeds()
    ids = {f[0] for f in feeds}
    assert "bcb_sgs" in ids
    assert "ibge_sidra" in ids
    assert "bls_v1" in ids
    assert len(feeds) == 3

    # Verifica detalhes de cada uma
    bcb = get_source_by_id("bcb_sgs")
    assert bcb is not None
    assert bcb.category == "central_bank"
    assert bcb.format == "json"
    assert bcb.enabled_default is False
    assert bcb.terms_status == "candidate"
    assert "nao confirmados" in bcb.license_reuse_summary.lower()

    ibge = get_source_by_id("ibge_sidra")
    assert ibge is not None
    assert ibge.category == "economic"
    assert "termos nao confirmados" in ibge.license_reuse_summary.lower()

    bls = get_source_by_id("bls_v1")
    assert bls is not None
    assert bls.category == "economic"
    assert "citar data de acesso" in bls.license_reuse_summary.lower()


def test_macro_sources_not_enabled_by_default():
    """Fontes macro NÃO estão habilitadas por padrão (enabled_default=False)."""
    from engine.data.source_registry import enabled_by_default
    enabled = enabled_by_default()
    enabled_ids = {s.id for s in enabled}
    # Habilitados por padrao: os 7 bancos centrais das moedas do
    # universo (v22x36f item 9, decisão registrada: multi-moeda).
    assert enabled_ids == {"federal_reserve", "ecb", "boc_press",
                           "boj_whatsnew", "rba_media", "rbnz_news",
                           "snb_news"}
    assert "bcb_sgs" not in enabled_ids
    assert "ibge_sidra" not in enabled_ids
    assert "bls_v1" not in enabled_ids


# ===================== Testes loops (cancelamento) =====================

async def _run_loop_once(collector, interval_s=0.01):
    """Executa loop uma vez e cancela."""
    stop_event = asyncio.Event()
    task = asyncio.create_task(run_bcb_macro_loop(collector, interval_s=interval_s, stop_event=stop_event))
    await asyncio.sleep(0.02)
    stop_event.set()
    await task


@pytest.mark.asyncio
async def test_bcb_loop_cancellation(temp_db, fake_clock):
    """Loop BCB responde ao cancelamento via stop_event."""
    http = FakeHTTPClient({
        "https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json": [
            {"data": "01/11/2023", "valor": "13.75"},
        ],
    })
    collector = BCBMacroCollector(temp_db, http, series_codes=(11,), clock=fake_clock)
    stop_event = asyncio.Event()
    task = asyncio.create_task(run_bcb_macro_loop(collector, interval_s=0.01, stop_event=stop_event))
    await asyncio.sleep(0.03)
    stop_event.set()
    await task
    # Deve ter completado sem erro


@pytest.mark.asyncio
async def test_ibge_loop_cancellation(temp_db, fake_clock):
    """Loop IBGE responde ao cancelamento."""
    http = FakeHTTPClient({
        "https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/last%2012/variaveis/63?localidades=N1[all]": [
            {"id": "1737", "variavel": "63", "localidade": "1", "resultados": [{"periodo": "202311", "valor": "4.62"}]},
        ],
    })
    collector = IGBEMacroCollector(temp_db, http, configs=((1737, 63, "IPCA"),), clock=fake_clock)
    stop_event = asyncio.Event()
    task = asyncio.create_task(run_ibge_macro_loop(collector, interval_s=0.01, stop_event=stop_event))
    await asyncio.sleep(0.03)
    stop_event.set()
    await task


@pytest.mark.asyncio
async def test_bls_loop_cancellation(temp_db, fake_clock):
    """Loop BLS responde ao cancelamento."""
    http = FakeHTTPClient({
        "https://api.bls.gov/publicAPI/v1/timeseries/data/": {
            "status": "REQUEST_SUCCEEDED",
            "Results": {"series": [{"seriesID": "LNS14000000", "data": [{"year": "2023", "period": "M11", "value": "3.9"}]}]},
        },
    })
    collector = BLSMacroCollector(temp_db, http, series_ids=("LNS14000000",), clock=fake_clock)
    stop_event = asyncio.Event()
    task = asyncio.create_task(run_bls_macro_loop(collector, interval_s=0.01, stop_event=stop_event))
    await asyncio.sleep(0.03)
    stop_event.set()
    await task
