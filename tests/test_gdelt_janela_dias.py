"""Janela de dias do GDELT: aritmetica de data (virada de mes) e GKG de 14 digitos.

Os testes antigos de get_recent_* (test_gdelt_events.py) dependem do relogio real
(fixture de 20261117 contra 'hoje') e ficam byte-identicos; estes fixam now_day.
"""
import asyncio
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from engine.data.gdelt_events import GdeltEventsClient, _janela_dias
from tests.test_gdelt_events import (
    EVENTS_LASTUPDATE, EVENTS_ZIP, GKG_LASTUPDATE, GKG_ZIP,
    FakeGdeltEventsClient, FakeGdeltEventsResponse,
)


def test_janela_virada_de_mes():
    assert _janela_dias(20261203, 7) == (20261203, 20261126)
    assert _janela_dias(20260301, 7) == (20260301, 20260222)
    assert _janela_dias(20270101, 7) == (20270101, 20261225)


def _client_com_dados(tmp):
    client = GdeltEventsClient(Path(tmp) / "g.db")
    client._client = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt":
            FakeGdeltEventsResponse(200, (EVENTS_LASTUPDATE + chr(10) + GKG_LASTUPDATE).encode()),
        EVENTS_LASTUPDATE.split()[2]: FakeGdeltEventsResponse(200, EVENTS_ZIP),
        GKG_LASTUPDATE.split()[2]: FakeGdeltEventsResponse(200, GKG_ZIP),
    })
    return client


def test_recent_com_now_day_fixo_e_virada_de_mes():
    async def run():
        with tempfile.TemporaryDirectory() as tmp:
            c = _client_com_dados(tmp)
            await c.process_new_files(file_types=("events", "gkg"))
            await c.close()
            assert len(c.get_recent_events(window_days=7, now_day=20261120)) == 3
            assert len(c.get_recent_gkg(window_days=7, now_day=20261120)) == 2
            # 20261122 - 7 dias = 20261115 (inclui 17/11); fora da janela com 3 dias
            assert len(c.get_recent_events(window_days=3, now_day=20261122)) == 0
            # virada: 17/11 esta a 14 dias de 01/12; 7 dias de janela nao pega
            assert c.get_recent_events(window_days=7, now_day=20261201) == []
            assert len(c.get_recent_events(window_days=14, now_day=20261201)) == 3
    asyncio.run(run())


def test_gkg_data_de_14_digitos_entra_na_janela():
    async def run():
        with tempfile.TemporaryDirectory() as tmp:
            c = _client_com_dados(tmp)
            await c.process_new_files(file_types=("gkg",))
            await c.close()
            with closing(sqlite3.connect(c.db_path)) as conn, conn:
                conn.execute("UPDATE gdelt_gkg SET date = 20261117093000")
            assert len(c.get_recent_gkg(window_days=7, now_day=20261117)) == 2
            assert len(c.get_recent_gkg(window_days=7, now_day=20261125)) == 0
    asyncio.run(run())
