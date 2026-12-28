"""Official Calendar Runtime - fetches and parses official economic calendars.

No HTTP factory, no scheduling, no disk, no retries, no default source.
Explicit refresh only, allowlisted sources only.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from engine.data.official_calendar_cache import OfficialCalendarCache
from engine.data.economic_calendar import parse_ecb_statistical_calendar, parse_fomc_calendar
from engine.data.bea_calendar import parse_bea_calendar


# Allowlisted sources: source -> (url, parser)
_SOURCES: dict[str, tuple[str, Callable[[str], list[dict]]]] = {
    "ECB": (
        "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html",
        parse_ecb_statistical_calendar,
    ),
    "FOMC": (
        "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
        parse_fomc_calendar,
    ),
    # bug 14: a pagina principal nao traz a tabela no HTML servido
    # (parser retorna vazio); a rota completa traz a tabela.
    "BEA": (
        "https://www.bea.gov/news/schedule/full",
        parse_bea_calendar,
    ),
}


class OfficialCalendarRuntime:
    """Runtime for fetching and caching official calendar data."""

    def __init__(
        self,
        http_client,
        *,
        ttl_s: int | float,
        timeout_s: int | float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        # Validate ttl_s: positive finite int/float, not bool
        if isinstance(ttl_s, bool) or not isinstance(ttl_s, (int, float)):
            raise TypeError("ttl_s must be int or float, not bool")
        if not (ttl_s > 0 and ttl_s == ttl_s and ttl_s != float("inf") and ttl_s != float("-inf")):
            raise ValueError("ttl_s must be positive finite number")

        # Validate timeout_s: positive finite int/float <= 60, not bool
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)):
            raise TypeError("timeout_s must be int or float, not bool")
        if not (timeout_s > 0 and timeout_s == timeout_s and timeout_s != float("inf") and timeout_s != float("-inf")):
            raise ValueError("timeout_s must be positive finite number")
        if timeout_s > 60:
            raise ValueError("timeout_s must be <= 60")

        # Validate clock: callable
        if not callable(clock):
            raise TypeError("clock must be callable")

        self._http_client = http_client
        self._timeout_s = float(timeout_s)
        self._cache = OfficialCalendarCache(ttl_s=ttl_s, clock=clock)

    async def refresh(self, source: str) -> list[dict]:
        """Fetch and parse a source, updating cache on success.

        Args:
            source: One of "ECB", "FOMC", "BEA".

        Returns:
            Deep copy of the newly cached data.

        Raises:
            ValueError: If source is unknown.
            asyncio.TimeoutError: If request times out.
            HTTP errors propagate from raise_for_status.
            Any exception from parser propagates.
            ValueError: If parser returns empty list (no data).
        """
        # Validate source before any HTTP
        if source not in _SOURCES:
            raise ValueError(f"unknown source: {source}")

        url, parser = _SOURCES[source]

        # Fetch with timeout
        async def fetch() -> bytes:
            response = await asyncio.wait_for(
                self._http_client.get(url),
                timeout=self._timeout_s,
            )
            response.raise_for_status()
            text = response.text
            if not isinstance(text, str):
                raise TypeError("response.text must return str")
            return text.encode("utf-8")

        # Parse and validate via cache
        def parse_wrapper(payload: bytes) -> list[dict]:
            parsed = parser(payload.decode("utf-8"))
            if not parsed:  # Empty list = no data, fail closed
                raise ValueError(f"parser returned empty list for {source}")
            return parsed

        # Cache handles atomic replace on success only
        return await self._cache.refresh(fetch, parse_wrapper, key=source)

    def get(self, source: str) -> list[dict] | None:
        """Get cached data if fresh, else None.

        Args:
            source: One of "ECB", "FOMC", "BEA".

        Returns:
            Deep copy of cached data if fresh, else None.
        """
        return self._cache.get(key=source)
