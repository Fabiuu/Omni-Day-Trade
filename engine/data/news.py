"""Calendário econômico e notícias RSS para contexto dos agentes."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import httpx

from engine.models import EconEvent
from engine.storage import db

HIGH_IMPACT = 4
BLACKOUT_WINDOW_MIN = 15
USER_AGENT = "OmniDayT/1.0 (personal demo project)"


class EconomicCalendar:
    def __init__(self, client, db_path: str):
        self.client = client
        self.db_path = db_path

    async def refresh(self, days_ahead: int = 2) -> list[EconEvent]:
        # A API fornece o calendário sem autenticação. `days_ahead` é mantido
        # na assinatura para permitir configuração do ciclo; a chamada definida
        # pela API nesta tarefa não envia datas.
        response = await self.client.call({"economic_calendar": 1})
        payload = response.get("economic_calendar", response)
        events: list[EconEvent] = []
        for item in payload.get("events", []):
            forecast = item.get("forecast", "")
            previous = item.get("previous", "")
            actual = item.get("actual", "")
            events.append(EconEvent(
                release_date=int(item.get("release_date", 0)),
                currency=str(item.get("currency", "")),
                event_name=str(item.get("event_name", "")),
                impact=int(item.get("impact", 0)),
                forecast=str(forecast.get("display_value", "") if isinstance(forecast, dict) else forecast),
                previous=str(previous.get("display_value", "") if isinstance(previous, dict) else previous),
                actual=str(actual.get("display_value", "") if isinstance(actual, dict) else actual),
            ))
        conn = db.connect(self.db_path)
        try:
            db.insert_econ_events(conn, events)
        finally:
            conn.close()
        return events

    @staticmethod
    def is_blackout(epoch_now: int, events: list[EconEvent]) -> bool:
        window = BLACKOUT_WINDOW_MIN * 60
        return any(
            event.impact >= HIGH_IMPACT
            and abs(event.release_date - epoch_now) <= window
            for event in events
        )


class NewsFeed:
    async def fetch(self, url: str) -> list[dict[str, str]]:
        async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": USER_AGENT}) as client:
            response = await client.get(url)
            response.raise_for_status()
        root = ET.fromstring(response.content)
        items: list[dict[str, str]] = []
        for item in root.findall(".//item")[:20]:
            items.append({
                "title": (item.findtext("title") or "").strip(),
                "link": (item.findtext("link") or "").strip(),
                "published": (item.findtext("pubDate") or "").strip(),
            })
        return items
