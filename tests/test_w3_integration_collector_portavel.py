"""Versao portavel do teste de integracao do coletor (Windows).

O teste antigo (test_w3_integration_collector.py) fica byte-identico. Ele abre
'with sqlite3.connect(db_path) as verify', que faz commit mas NAO fecha a
conexao: no Windows o TemporaryDirectory falha com WinError 32. Aqui o mesmo
corpo usa closing(...). Mesmas assercoes, mesmos mocks (importados do antigo).
"""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from engine.collector_work import collector_work
from engine.data.economic_calendar import EconomicCalendarCollector
from engine.data.myfxbook_sentiment import MyfxbookSentimentCollector
from tests.test_w3_integration_collector import (
    MYFXBOOK_SAMPLE_XML, MockHttpClient, MockPublicDerivClient,
    make_test_recorder_factory,
)


@pytest.mark.asyncio
async def test_collector_work_um_ciclo_portavel(monkeypatch):
    """Roda 1 ciclo do collector_work com TODAS as fontes mockadas e verifica linhas no banco."""
    
    # 1) Banco SQLite temporário
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "coletor.db")
        
        # 2) Env de escopo DEMO forçado (como engine/coletor.py faz)
        monkeypatch.setenv("DERIV_API_TOKEN", "")
        monkeypatch.setenv("DERIV_WS_URL", "wss://api.derivws.com/trading/v1/options/ws/public")
        monkeypatch.setenv("DERIV_SYMBOLS", "R_100")
        monkeypatch.setenv("DATABASE_PATH", db_path)
        monkeypatch.setenv("ODT_HOME", tmpdir)
        
        # Limpa cache de settings
        from engine.config import get_settings
        get_settings.cache_clear()
        
        # 3) Cria mocks para TODAS as fontes
        banco_pronto = threading.Event()

        class DerivAposBootstrap(MockPublicDerivClient):
            async def connect(self):
                # TickRecorder chama connect do cliente apos aplicar o esquema SQLite.
                banco_pronto.set()
                await super().connect()

        mock_deriv = DerivAposBootstrap(log=None, ticks_to_send=3)
        mock_http = MockHttpClient()
        
        # 4) Prepara factory para collector_work com Deriv mockado
        factory = make_test_recorder_factory(db_path, mock_deriv)
        
        # Para quando houver um tick persistido, nao por tempo presumido.
        stop_event = threading.Event()
        tick_persistido = threading.Event()
        erros_espera = []

        def espera_primeiro_tick():
            prazo = time.monotonic() + 3.0
            try:
                while not stop_event.is_set() and time.monotonic() < prazo:
                    if banco_pronto.is_set():
                        try:
                            with closing(sqlite3.connect(
                                Path(db_path).as_uri() + '?mode=ro', uri=True, timeout=0,
                            )) as conn:
                                if conn.execute("SELECT 1 FROM ticks LIMIT 1").fetchone():
                                    tick_persistido.set()
                                    return
                        except sqlite3.OperationalError as exc:
                            if not (str(exc) == 'no such table: ticks'
                                    or exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY,
                                                                sqlite3.SQLITE_LOCKED)):
                                raise
                    stop_event.wait(0.02)
            except Exception as exc:
                erros_espera.append(exc)
            finally:
                stop_event.set()

        stop_thread = threading.Thread(target=espera_primeiro_tick, daemon=True)
        stop_thread.start()
        try:
            collector_work(stop_event, factory=factory)
        finally:
            stop_event.set()
            stop_thread.join()
        if erros_espera:
            raise erros_espera[0]
        assert tick_persistido.is_set(), 'Nenhum tick simulado persistido em até 3 s'

        # 7) Também roda 1 ciclo das fontes HTTP (economic_calendar e myfxbook)
        # Economic Calendar
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cal = EconomicCalendarCollector(conn, mock_http)
        await cal.refresh()
        
        # Myfxbook Sentiment (enabled=True para criar tabela e escrever)
        myfx = MyfxbookSentimentCollector(conn, enabled=True, clock=time.time)
        myfx.parse_and_store(MYFXBOOK_SAMPLE_XML, fetched_at=int(time.time()))
        conn.close()
        
        # One offline GDELT cycle in the same SQLite database.
        from engine.data.gdelt_events import GdeltEventsClient
        from tests.test_gdelt_events import (
            FakeGdeltEventsClient, FakeGdeltEventsResponse,
            EVENTS_ZIP, GKG_ZIP, EVENTS_LASTUPDATE, GKG_LASTUPDATE,
        )
        gdelt = GdeltEventsClient(Path(db_path))
        gdelt._client = FakeGdeltEventsClient({
            "http://data.gdeltproject.org/gdeltv2/lastupdate.txt":
                FakeGdeltEventsResponse(200, (EVENTS_LASTUPDATE + chr(10) + GKG_LASTUPDATE).encode()),
            EVENTS_LASTUPDATE.split()[2]: FakeGdeltEventsResponse(200, EVENTS_ZIP),
            GKG_LASTUPDATE.split()[2]: FakeGdeltEventsResponse(200, GKG_ZIP),
        })
        try:
            gdelt_result = await gdelt.process_new_files(file_types=("events", "gkg"))
            assert gdelt_result["files_processed"] == 2
            assert gdelt_result["files_error"] == 0
        finally:
            await gdelt.close()

        from engine.data.rss_connector import RssPoller, FeedConfig, FeedRisk, upsert_feed_config
        from engine.data.rss_fixtures import build_rss20_client
        rss_conn = sqlite3.connect(db_path)
        rss_conn.row_factory = sqlite3.Row
        poller = RssPoller(rss_conn, http_client=build_rss20_client())
        cfg = FeedConfig(name="test", url="https://example.com/feed", risk=FeedRisk.LOW, enabled=True)
        upsert_feed_config(rss_conn, cfg)
        poller._feeds["test"] = cfg
        try:
            rss_result = await poller.poll_feed("test")
            assert rss_result.success
            assert len(rss_result.entries) >= 1
        finally:
            await poller.close()
            rss_conn.close()

        # 8) Verifica que o banco recebeu pelo menos 1 linha de CADA fonte
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        
        # Ticks (Deriv)
        ticks_count = conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0]
        assert ticks_count >= 1, f"Esperado >=1 tick, Got {ticks_count}"
        
        # Economic Calendar Events
        econ_count = conn.execute("SELECT COUNT(*) FROM economic_calendar_events").fetchone()[0]
        assert econ_count >= 1, f"Esperado >=1 evento econômico, Got {econ_count}"
        
        # Myfxbook Sentiment Snapshots
        myfx_count = conn.execute("SELECT COUNT(*) FROM myfxbook_sentiment_snapshots").fetchone()[0]
        assert myfx_count >= 1, f"Esperado >=1 snapshot myfxbook, Got {myfx_count}"
        
        conn.close()
        
        with closing(sqlite3.connect(db_path)) as verify:
            for table in ("gdelt_events", "gdelt_gkg", "rss_entries"):
                count = verify.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                assert count >= 1, f"Expected persisted rows in {table}, got {count}"

        print(f"✓ Ticks: {ticks_count}, Economic Calendar: {econ_count}, Myfxbook: {myfx_count}")
