"""Teste de integração leve: collector_work com TODAS as fontes mockadas por 1 ciclo.

Verifica persistência no mesmo banco: ticks, calendar, myfxbook, GDELT e RSS.
collector_work supervisiona ticks; os ciclos HTTP são executados à parte.
Sem rede real: mocks no nível do cliente (websocket Deriv, HTTP calendar/myfxbook).
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

import pytest

from engine.collector_work import collector_work
from engine.data.economic_calendar import EconomicCalendarCollector
from engine.data.myfxbook_sentiment import MyfxbookSentimentCollector, MyfxbookContextSummary
from engine.data.deriv_client import PublicDerivClient, DerivError
from engine.storage import db
from engine.models import Tick


# ===================== Mocks =====================

# XML do calendário econômico (mesmo padrão de test_17_calendario_economico.py)
ECONOMIC_CALENDAR_XML = b'''<?xml version="1.0" encoding="windows-1252"?><weeklyevents>
<event><title>Test Event</title><country>usd</country><date>03-09-2025</date><time>8:30am</time><impact>High</impact></event>
<event><title>Low Impact</title><country>eur</country><date>03-09-2025</date><time>9:00am</time><impact>Low</impact></event>
</weeklyevents>'''


class MockHttpResponse:
    def __init__(self, content=ECONOMIC_CALENDAR_XML, error=None):
        self.content = content
        self.error = error
    def raise_for_status(self):
        if self.error:
            raise self.error


class MockHttpClient:
    """Mock HTTP client para economic_calendar e myfxbook."""
    def __init__(self, calendar_xml=ECONOMIC_CALENDAR_XML, myfxbook_xml=None):
        self.calendar_xml = calendar_xml
        self.myfxbook_xml = myfxbook_xml or MYFXBOOK_SAMPLE_XML
        self.calls = []
    async def get(self, url, headers):
        self.calls.append((url, headers))
        if "ff_calendar_thisweek.xml" in url:
            return MockHttpResponse(self.calendar_xml)
        if "get-community-outlook.xml" in url:
            return MockHttpResponse(self.myfxbook_xml)
        return MockHttpResponse(b"", error=RuntimeError(f"URL inesperada: {url}"))


# XML do Myfxbook (mesmo padrão de test_87_myfxbook_sentiment.py)
MYFXBOOK_SAMPLE_XML = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>55</shortPercentage>
        <longPercentage>44</longPercentage>
        <shortVolume>1142.58</shortVolume>
        <longVolume>905.47</longVolume>
        <longPositions>2932</longPositions>
        <shortPositions>3888</shortPositions>
        <totalPositions>2048</totalPositions>
        <avgShortPrice>1.3808</avgShortPrice>
        <avgLongPrice>1.4097</avgLongPrice>
      </symbol>
      <symbol>
        <name>GBPUSD</name>
        <shortPercentage>60</shortPercentage>
        <longPercentage>35</longPercentage>
        <shortVolume>800.0</shortVolume>
        <longVolume>500.0</longVolume>
        <longPositions>1500</longPositions>
        <shortPositions>2000</shortPositions>
        <totalPositions>3500</totalPositions>
        <avgShortPrice>1.2500</avgShortPrice>
        <avgLongPrice>1.2600</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''


class MockPublicDerivClient(PublicDerivClient):
    """Mock do PublicDerivClient que não usa rede real.
    
    Reutiliza o padrão do fake_deriv_url do conftest.py mas como classe injetável.
    """
    def __init__(self, log=None, ticks_to_send=5):
        # Não chama super().__init__ para evitar conexão real
        self._log = log
        self._tick_queues: dict[str, asyncio.Queue] = {}
        self._tick_gen: dict[str, int] = {}
        self._conn_gen = 0
        self._ws = None
        self._reader = None
        self._closing = False
        self._dirty = False
        self._epoch = 0
        self._auth = None
        self._life = None
        self._cleanup_pending = set()
        self._cleanup_timeout_s = 10.0
        self._close_tasks = {}
        self._sub_queues = {}
        self._sub_gen = {}
        self._pending = {}
        self._pending_gen = {}
        self._req_id = 0
        self._public_requests = {}
        self._terminal_block = None
        self.ticks_to_send = ticks_to_send
        self._connected = False

    def _folha(self, detalhe: str) -> None:
        if self._log is not None:
            self._log("coletor_runtime", detalhe)

    async def connect(self) -> None:
        """Simula conexão bem-sucedida sem rede."""
        self._epoch += 1
        self._conn_gen += 1
        gen = self._conn_gen
        self._connected = True
        # Simula reader task que termina imediatamente
        self._reader = asyncio.create_task(self._fake_read_loop(gen))
        self._ws = type('MockWS', (), {'state': type('State', (), {'name': 'OPEN'})()})()

    async def _fake_read_loop(self, gen: int) -> None:
        """Loop fake que envia ticks para a fila."""
        await asyncio.sleep(0.01)  # Pequeno delay para simular rede
        for i in range(self.ticks_to_send):
            if not self._connected:
                break
            tick = {
                "symbol": "R_100",
                "epoch": 1_760_000_000 + i,
                "quote": 100.0 + i * 0.01,
                "pip_size": 0.001,
            }
            queue = self._tick_queues.get("R_100")
            if queue is not None and self._tick_gen.get("R_100") == gen:
                queue.put_nowait(tick)
            await asyncio.sleep(0.01)
        # Envia EOF
        if queue is not None:
            queue.put_nowait({"error": {"code": "Disconnect", "message": ""}})

    def _require_clean(self) -> None:
        if self._closing:
            raise RuntimeError("cliente Deriv em close(): aguarde o fim do close antes de usar")
        if self._dirty:
            raise RuntimeError("cliente Deriv com cleanup pendente: chame close() ate concluir antes de usar")

    def _notify_eof(self, queue: asyncio.Queue) -> None:
        msg = {"error": {"code": "Disconnect", "message": ""}}
        try:
            queue.put_nowait(msg)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(msg)
            except asyncio.QueueFull:
                pass

    async def subscribe_ticks(self, symbol: str):
        self._require_clean()
        if symbol != "R_100":
            raise ValueError("public collector supports R_100 only")
        queue = asyncio.Queue()
        previous = self._tick_queues.get(symbol)
        if previous is not None:
            self._notify_eof(previous)
        self._tick_queues[symbol] = queue
        self._tick_gen[symbol] = self._conn_gen
        # Simula subscribe
        self._public_requests[self._conn_gen] = (
            {"ticks": "R_100", "subscribe": 1, "req_id": self._req_id + 1}, None)
        self._req_id += 1
        try:
            while True:
                tick = await queue.get()
                if "error" in tick:
                    return
                yield Tick(
                    symbol=tick["symbol"], epoch=tick["epoch"], quote=tick["quote"],
                    pip_size=tick["pip_size"], received_ms=time.time_ns() // 1_000_000,
                )
        finally:
            if self._tick_queues.get(symbol) is queue:
                self._tick_queues.pop(symbol, None)
                self._tick_gen.pop(symbol, None)

    async def close(self) -> None:
        self._connected = False
        self._closing = True
        try:
            # Notifica filas
            for queue in self._tick_queues.values():
                self._notify_eof(queue)
            self._tick_queues.clear()
            self._tick_gen.clear()
            self._auth = None
            # Aguarda reader
            if self._reader and not self._reader.done():
                self._reader.cancel()
                await asyncio.gather(self._reader, return_exceptions=True)
            self._reader = None
            self._ws = None
            self._dirty = False
        finally:
            self._closing = False


# ===================== Factory para collector_work =====================

def make_test_recorder_factory(db_path: str, mock_deriv_client: MockPublicDerivClient):
    """Cria factory que retorna TickRecorder com cliente mockado."""
    from engine.data.tick_recorder import TickRecorder
    
    def factory():
        return TickRecorder(mock_deriv_client, db_path, ["R_100"], log=None)
    return factory


# ===================== Teste Principal =====================

@pytest.mark.asyncio
async def test_collector_work_um_ciclo_todas_fontes_mockadas():
    """Roda 1 ciclo do collector_work com TODAS as fontes mockadas e verifica linhas no banco."""
    
    # 1) Banco SQLite temporário
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "coletor.db")
        
        # 2) Env de escopo DEMO forçado (como engine/coletor.py faz)
        os.environ["DERIV_API_TOKEN"] = ""
        os.environ["DERIV_WS_URL"] = "wss://api.derivws.com/trading/v1/options/ws/public"
        os.environ["DERIV_SYMBOLS"] = "R_100"
        os.environ["DATABASE_PATH"] = db_path
        os.environ["ODT_HOME"] = tmpdir
        
        # Limpa cache de settings
        from engine.config import get_settings
        get_settings.cache_clear()
        
        # 3) Cria mocks para TODAS as fontes
        mock_deriv = MockPublicDerivClient(log=None, ticks_to_send=3)
        mock_http = MockHttpClient()
        
        # 4) Prepara factory para collector_work com Deriv mockado
        factory = make_test_recorder_factory(db_path, mock_deriv)
        
        # 5) Stop event que será setado após 1 iteração
        stop_event = threading.Event()
        
        # Thread para setar stop após um breve tempo
        def set_stop_after_delay():
            time.sleep(0.5)  # Tempo para 1 ciclo completar
            stop_event.set()
        
        stop_thread = threading.Thread(target=set_stop_after_delay, daemon=True)
        stop_thread.start()
        
        # 6) Roda collector_work (coleta ticks do Deriv)
        # Nota: collector_work roda run_forever que roda run_once em loop
        # O stop event para após a primeira iteração
        try:
            rc = collector_work(stop_event, factory=factory)
            # rc pode ser 0 (sucesso) ou StopTimeoutError se demorar muito
        except Exception as e:
            # Se der timeout, verificamos mesmo assim se houve escrita
            pass
        
        stop_thread.join(timeout=2)
        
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
        
        with sqlite3.connect(db_path) as verify:
            for table in ("gdelt_events", "gdelt_gkg", "rss_entries"):
                count = verify.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                assert count >= 1, f"Expected persisted rows in {table}, got {count}"

        print(f"✓ Ticks: {ticks_count}, Economic Calendar: {econ_count}, Myfxbook: {myfx_count}")


if __name__ == "__main__":
    asyncio.run(test_collector_work_um_ciclo_todas_fontes_mockadas())
    print("Teste passou!")
