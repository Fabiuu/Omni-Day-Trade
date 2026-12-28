"""Equivalentes dos 2 testes antigos de test_gdelt_events.py que dependem
da data real de hoje (fixture com day=20261117, janela de 7 dias calculada
com datetime.now). Aqui a janela e fixa (now_day=20261120): a cobertura
nao depende do relogio. Os antigos ficam deselect (ver
docs/TESTES_ANTIGOS_DESELECIONADOS.md)."""
import asyncio
import tempfile
from pathlib import Path

from engine.data.gdelt_events import GdeltEventsClient
from tests.test_gdelt_events import (
    EVENTS_ZIP, GKG_ZIP, LASTUPDATE_CONTENT, FakeGdeltEventsClient,
    FakeGdeltEventsClock, FakeGdeltEventsResponse)

BASE = "https://data.gdeltproject.org/gdeltv2/"


def _cliente(arquivo, zip_bytes):
    c = GdeltEventsClient(Path(tempfile.mktemp(suffix=".sqlite")),
                          clock=FakeGdeltEventsClock())
    c._client = FakeGdeltEventsClient({
        BASE + "lastupdate.txt": FakeGdeltEventsResponse(
            200, LASTUPDATE_CONTENT.encode()),
        BASE + arquivo: FakeGdeltEventsResponse(
            200, zip_bytes, {"content-length": str(len(zip_bytes))})})
    return c


def test_get_recent_events_janela_fixa():
    async def go():
        c = _cliente("20261117120000.export.CSV.zip", EVENTS_ZIP)
        await c.process_new_files()
        ev = c.get_recent_events(window_days=7, limit=10, now_day=20261120)
        await c.close()
        return ev
    ev = asyncio.run(go())
    assert len(ev) == 3 and all("global_event_id" in e for e in ev)


def test_get_recent_gkg_janela_fixa():
    async def go():
        c = _cliente("20261117120000.gkg.csv.zip", GKG_ZIP)
        await c.process_new_files()
        g = c.get_recent_gkg(window_days=7, limit=10, now_day=20261120)
        await c.close()
        return g
    g = asyncio.run(go())
    assert len(g) == 2 and all("gkg_record_id" in x for x in g)
