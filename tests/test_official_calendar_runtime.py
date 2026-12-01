"""Tests for OfficialCalendarRuntime - fake async client, no HTTP."""

import asyncio
import time
from pathlib import Path
from typing import Callable, Awaitable

import pytest
import httpx

from engine.data.official_calendar_runtime import OfficialCalendarRuntime


# Fixture paths
FIXTURES_DIR = Path(__file__).parent / "fixtures"
ECB_FIXTURE = FIXTURES_DIR / "ecb-stats-calendar.html"
BEA_FIXTURE = FIXTURES_DIR / "bea_calendar.html"
FOMC_FIXTURE = FIXTURES_DIR / "fomc-full-20261118.html"


class FakeClock:
    """Fake monotonic clock for testing."""

    def __init__(self, initial: float = 0.0) -> None:
        self._time = initial

    def __call__(self) -> float:
        return self._time

    def advance(self, delta: float) -> None:
        self._time += delta

    def set(self, value: float) -> None:
        self._time = value


class FakeResponse:
    """Fake HTTP response - matches httpx.Response contract (text is property)."""

    def __init__(self, text: str, status: int = 200) -> None:
        self._text = text
        self._status = status

    @property
    def text(self) -> str:
        return self._text

    def raise_for_status(self) -> None:
        if self._status >= 400:
            raise RuntimeError(f"HTTP {self._status}")

    def set_text(self, value: str | bytes | None) -> None:
        """Set internal _text for testing non-string text values."""
        self._text = value  # type: ignore[assignment]


class FakeClient:
    """Fake async HTTP client with controllable behavior."""

    def __init__(self) -> None:
        self._responses: dict[str, FakeResponse] = {}
        self._delays: dict[str, float] = {}
        self._calls: list[str] = []

    def set_response(self, url: str, text: str, status: int = 200) -> None:
        self._responses[url] = FakeResponse(text, status)

    def set_delay(self, url: str, delay: float) -> None:
        self._delays[url] = delay

    async def get(self, url: str) -> FakeResponse:
        self._calls.append(url)
        if url in self._delays:
            await asyncio.sleep(self._delays[url])
        if url not in self._responses:
            raise RuntimeError(f"No response configured for {url}")
        return self._responses[url]

    def get_calls(self) -> list[str]:
        return list(self._calls)

    def clear_calls(self) -> None:
        self._calls.clear()


def load_fixture(path: Path) -> str:
    """Load fixture file as string."""
    return path.read_text(encoding="utf-8")


class TestOfficialCalendarRuntimeInitialization:
    """Test runtime initialization and validation."""

    def test_valid_params(self) -> None:
        client = FakeClient()
        clock = FakeClock()
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)
        assert runtime._timeout_s == 10.0
        assert runtime._cache._ttl_s == 60.0
        assert runtime._cache._clock is clock

    def test_ttl_validation_int(self) -> None:
        client = FakeClient()
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10)
        assert runtime._cache._ttl_s == 60.0

    def test_ttl_validation_float(self) -> None:
        client = FakeClient()
        runtime = OfficialCalendarRuntime(client, ttl_s=60.5, timeout_s=10)
        assert runtime._cache._ttl_s == 60.5

    def test_ttl_zero_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(ValueError):
            OfficialCalendarRuntime(client, ttl_s=0, timeout_s=10)

    def test_ttl_negative_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(ValueError):
            OfficialCalendarRuntime(client, ttl_s=-1, timeout_s=10)

    def test_ttl_nan_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(ValueError):
            OfficialCalendarRuntime(client, ttl_s=float("nan"), timeout_s=10)

    def test_ttl_inf_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(ValueError):
            OfficialCalendarRuntime(client, ttl_s=float("inf"), timeout_s=10)

    def test_ttl_bool_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(TypeError):
            OfficialCalendarRuntime(client, ttl_s=True, timeout_s=10)  # type: ignore

    def test_timeout_validation_int(self) -> None:
        client = FakeClient()
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10)
        assert runtime._timeout_s == 10.0

    def test_timeout_zero_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(ValueError):
            OfficialCalendarRuntime(client, ttl_s=60, timeout_s=0)

    def test_timeout_negative_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(ValueError):
            OfficialCalendarRuntime(client, ttl_s=60, timeout_s=-1)

    def test_timeout_gt_60_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(ValueError):
            OfficialCalendarRuntime(client, ttl_s=60, timeout_s=61)

    def test_timeout_bool_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(TypeError):
            OfficialCalendarRuntime(client, ttl_s=60, timeout_s=True)  # type: ignore

    def test_clock_not_callable_invalid(self) -> None:
        client = FakeClient()
        with pytest.raises(TypeError):
            OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock="not callable")  # type: ignore

    def test_no_network_at_construction(self) -> None:
        """Verify no HTTP calls at construction."""
        client = FakeClient()
        OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10)
        assert client.get_calls() == []


class TestOfficialCalendarRuntimeRefresh:
    """Test refresh() behavior with fake client."""

    @pytest.mark.asyncio
    async def test_refresh_ecb_success(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_html = load_fixture(ECB_FIXTURE)
        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        client.set_response(ecb_url, ecb_html)

        data = await runtime.refresh("ECB")

        # Verify exact URL called
        assert client.get_calls() == [ecb_url]
        # Verify non-empty data returned
        assert len(data) > 0
        # Verify structure of first event
        assert "title" in data[0]
        assert "epoch" in data[0]
        assert "currency" in data[0]
        assert data[0]["currency"] == "EUR"
        assert data[0]["source"] == "ECB"

    @pytest.mark.asyncio
    async def test_refresh_fomc_success(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        fomc_html = load_fixture(FOMC_FIXTURE)
        fomc_url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
        client.set_response(fomc_url, fomc_html)

        data = await runtime.refresh("FOMC")

        # Verify exact URL called
        assert client.get_calls() == [fomc_url]
        # Verify non-empty data returned
        assert len(data) > 0
        # Verify structure of first event
        assert "date_start" in data[0]
        assert "source" in data[0]
        assert data[0]["source"] == "FOMC"
        assert data[0]["currency"] == "USD"
        # Unknown epoch preserved as None
        assert data[0]["epoch"] is None

    @pytest.mark.asyncio
    async def test_refresh_bea_success(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        bea_html = load_fixture(BEA_FIXTURE)
        bea_url = "https://www.bea.gov/news/schedule"
        client.set_response(bea_url, bea_html)

        data = await runtime.refresh("BEA")

        # Verify exact URL called
        assert client.get_calls() == [bea_url]
        # Verify non-empty data returned
        assert len(data) > 0
        # Verify structure of first event
        assert "title" in data[0]
        assert "epoch" in data[0]
        assert "currency" in data[0]
        assert data[0]["currency"] == "USD"
        assert data[0]["source"] == "BEA"

    @pytest.mark.asyncio
    async def test_refresh_unknown_source_raises_before_http(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        with pytest.raises(ValueError, match="unknown source"):
            await runtime.refresh("UNKNOWN")

        # No HTTP call should have been made
        assert client.get_calls() == []

    @pytest.mark.asyncio
    async def test_refresh_timeout_raises_no_cache(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=0.01, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        # Set a delay longer than timeout
        client.set_delay(ecb_url, 0.1)
        client.set_response(ecb_url, "dummy")

        with pytest.raises(asyncio.TimeoutError):
            await runtime.refresh("ECB")

        # Cache should be empty (fail closed, no stale)
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    async def test_refresh_http_error_raises_no_cache(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        client.set_response(ecb_url, "Not Found", status=404)

        with pytest.raises(RuntimeError, match="HTTP 404"):
            await runtime.refresh("ECB")

        # Cache should be empty
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    async def test_refresh_parse_empty_raises_no_cache(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        # Empty HTML that parser will return empty list for
        client.set_response(ecb_url, "<html><body>No data</body></html>")

        with pytest.raises(ValueError, match="empty list"):
            await runtime.refresh("ECB")

        # Cache should be empty
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    async def test_refresh_wrong_text_raises_no_cache(self) -> None:
        """Parser exception (e.g. wrong format) should propagate and not cache."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        # Malformed HTML that will cause parser to fail
        client.set_response(ecb_url, "not valid html for parser")

        with pytest.raises(Exception):
            await runtime.refresh("ECB")

        # Cache should be empty
        assert runtime.get("ECB") is None


class TestOfficialCalendarRuntimeNonStringText:
    """Test rejection of non-string response.text values."""

    @pytest.mark.asyncio
    async def test_refresh_bytes_text_rejected(self) -> None:
        """response.text returning bytes should raise TypeError, no cache."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        # Create a response where .text returns bytes (simulating broken client)
        bad_response = FakeResponse("dummy")
        bad_response.set_text(b"not a string")
        client._responses[ecb_url] = bad_response

        with pytest.raises(TypeError, match="response.text must return str"):
            await runtime.refresh("ECB")

        # Cache should be empty
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    async def test_refresh_none_text_rejected(self) -> None:
        """response.text returning None should raise TypeError, no cache."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        bad_response = FakeResponse("dummy")
        bad_response.set_text(None)
        client._responses[ecb_url] = bad_response

        with pytest.raises(TypeError, match="response.text must return str"):
            await runtime.refresh("ECB")

        # Cache should be empty
        assert runtime.get("ECB") is None


class TestOfficialCalendarRuntimeHttpxContract:
    """Test with real httpx.AsyncClient + MockTransport (zero network)."""

    @pytest.mark.asyncio
    async def test_httpx_mocktransport_success(self) -> None:
        """Offline test using httpx.AsyncClient with MockTransport serving local fixture."""
        clock = FakeClock(1000.0)
        ecb_html = load_fixture(ECB_FIXTURE)

        def handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
            return httpx.Response(200, text=ecb_html)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)
            data = await runtime.refresh("ECB")

        assert len(data) > 0
        assert data[0]["currency"] == "EUR"
        assert data[0]["source"] == "ECB"

    @pytest.mark.asyncio
    async def test_httpx_mocktransport_http_error(self) -> None:
        """HTTP status failure with actual MockTransport response."""
        clock = FakeClock(1000.0)

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, text="Not Found")

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)
            with pytest.raises(httpx.HTTPStatusError) as exc_info:
                await runtime.refresh("ECB")
            # Verify the exception has the correct status code
            assert exc_info.value.response.status_code == 404

        # Cache should be empty
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    async def test_httpx_mocktransport_timeout(self) -> None:
        """Timeout with MockTransport using asyncio.Event (no real sleep)."""
        clock = FakeClock(1000.0)
        event = asyncio.Event()

        async def slow_handler(request: httpx.Request) -> httpx.Response:
            await event.wait()  # Never completes
            return httpx.Response(200, text="ok")

        transport = httpx.MockTransport(slow_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=0.01, clock=clock)
            with pytest.raises(asyncio.TimeoutError):
                await runtime.refresh("ECB")

        # Cache should be empty
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad_body", ["", '{"broken":'])
    async def test_httpx_mocktransport_invalid_body(self, bad_body: str) -> None:
        """Offline test: empty string and invalid JSON body must raise ValueError, no cache."""
        clock = FakeClock(1000.0)

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=bad_body)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)
            with pytest.raises(ValueError):
                await runtime.refresh("ECB")

        # Cache should be empty
        assert runtime.get("ECB") is None


class TestOfficialCalendarRuntimeGet:
    """Test get() behavior."""

    @pytest.mark.asyncio
    async def test_get_initial_returns_none(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        assert runtime.get("ECB") is None
        assert runtime.get("FOMC") is None
        assert runtime.get("BEA") is None

    @pytest.mark.asyncio
    async def test_get_after_refresh_returns_copy(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        ecb_html = load_fixture(ECB_FIXTURE)
        client.set_response(ecb_url, ecb_html)

        data = await runtime.refresh("ECB")
        got = runtime.get("ECB")

        assert got == data
        assert got is not data  # Different object (deep copy)
        assert got is not runtime._cache._entries["ECB"][0]  # Different from internal

    @pytest.mark.asyncio
    async def test_get_fresh_within_ttl(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        ecb_html = load_fixture(ECB_FIXTURE)
        client.set_response(ecb_url, ecb_html)

        await runtime.refresh("ECB")
        clock.advance(30)  # Well within TTL
        got = runtime.get("ECB")

        assert got is not None
        assert len(got) > 0

    @pytest.mark.asyncio
    async def test_get_exact_ttl_boundary_expired(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        ecb_html = load_fixture(ECB_FIXTURE)
        client.set_response(ecb_url, ecb_html)

        await runtime.refresh("ECB")
        clock.advance(60.0)  # Exact TTL boundary - expired
        got = runtime.get("ECB")

        assert got is None

    @pytest.mark.asyncio
    async def test_get_beyond_ttl_expired(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        ecb_html = load_fixture(ECB_FIXTURE)
        client.set_response(ecb_url, ecb_html)

        await runtime.refresh("ECB")
        clock.advance(61.0)  # Beyond TTL
        got = runtime.get("ECB")

        assert got is None

    @pytest.mark.asyncio
    async def test_get_after_refresh_error_returns_none(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        client.set_response(ecb_url, "Not Found", status=404)

        with pytest.raises(RuntimeError):
            await runtime.refresh("ECB")

        # Cache should still be None
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    async def test_expired_then_error_does_not_revive(self) -> None:
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        ecb_html = load_fixture(ECB_FIXTURE)
        client.set_response(ecb_url, ecb_html)

        # Successful refresh
        await runtime.refresh("ECB")
        # Expire
        clock.advance(61.0)
        assert runtime.get("ECB") is None

        # Now error
        client.set_response(ecb_url, "Not Found", status=404)
        with pytest.raises(RuntimeError):
            await runtime.refresh("ECB")

        # Still None
        assert runtime.get("ECB") is None

    @pytest.mark.asyncio
    async def test_stale_error_does_not_renew_timestamp(self) -> None:
        """Same-key stale error must not renew cache timestamp."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        ecb_html = load_fixture(ECB_FIXTURE)
        client.set_response(ecb_url, ecb_html)

        # Successful refresh at t=1000
        await runtime.refresh("ECB")
        # Verify timestamp recorded
        entry = runtime._cache._entries.get("ECB")
        assert entry is not None
        original_timestamp = entry[1]
        assert original_timestamp == 1000.0

        # Expire at t=1061
        clock.advance(61.0)
        assert runtime.get("ECB") is None

        # Error on refresh at t=1061
        client.set_response(ecb_url, "Not Found", status=404)
        with pytest.raises(RuntimeError):
            await runtime.refresh("ECB")

        # Timestamp must NOT be renewed (still 1000.0)
        entry = runtime._cache._entries.get("ECB")
        assert entry is not None
        assert entry[1] == original_timestamp
        # Data should still be expired (get returns None)
        assert runtime.get("ECB") is None


class TestOfficialCalendarRuntimeKeyIsolation:
    """Test per-source isolation."""

    @pytest.mark.asyncio
    async def test_sources_data_isolated(self) -> None:
        """ECB, FOMC, BEA store independent data."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        fomc_url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
        bea_url = "https://www.bea.gov/news/schedule"

        client.set_response(ecb_url, load_fixture(ECB_FIXTURE))
        client.set_response(fomc_url, load_fixture(FOMC_FIXTURE))
        client.set_response(bea_url, load_fixture(BEA_FIXTURE))

        await runtime.refresh("ECB")
        await runtime.refresh("FOMC")
        await runtime.refresh("BEA")

        ecb_data = runtime.get("ECB")
        fomc_data = runtime.get("FOMC")
        bea_data = runtime.get("BEA")

        assert len(ecb_data) > 0
        assert len(fomc_data) > 0
        assert len(bea_data) > 0

        # Mutating ECB's returned copy doesn't affect FOMC
        ecb_data[0]["title"] = "mutated"
        assert runtime.get("ECB")[0]["title"] != "mutated"
        assert runtime.get("FOMC")[0]["title"] == fomc_data[0]["title"]
        assert runtime.get("BEA")[0]["title"] == bea_data[0]["title"]

    @pytest.mark.asyncio
    async def test_sources_independent_expiry(self) -> None:
        """ECB, FOMC, BEA expire independently."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        fomc_url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
        bea_url = "https://www.bea.gov/news/schedule"

        client.set_response(ecb_url, load_fixture(ECB_FIXTURE))
        client.set_response(fomc_url, load_fixture(FOMC_FIXTURE))
        client.set_response(bea_url, load_fixture(BEA_FIXTURE))

        await runtime.refresh("ECB")
        clock.advance(10.0)
        await runtime.refresh("FOMC")
        clock.advance(10.0)
        await runtime.refresh("BEA")

        # ECB at 1000, FOMC at 1010, BEA at 1020
        # Advance past TTL for ECB only
        clock.advance(51.0)  # Now at 1071, ECB age 71 > 60, FOMC age 61 > 60, BEA age 51 < 60
        assert runtime.get("ECB") is None
        assert runtime.get("FOMC") is None
        assert runtime.get("BEA") is not None

        # Advance more, BEA expires too
        clock.advance(10.0)  # Now at 1081, BEA age 61 > 60
        assert runtime.get("BEA") is None

    @pytest.mark.asyncio
    async def test_failure_one_source_doesnt_affect_others(self) -> None:
        """Fetch failure for ECB does not affect FOMC/BEA cached data."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        fomc_url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
        bea_url = "https://www.bea.gov/news/schedule"

        client.set_response(ecb_url, load_fixture(ECB_FIXTURE))
        client.set_response(fomc_url, load_fixture(FOMC_FIXTURE))
        client.set_response(bea_url, load_fixture(BEA_FIXTURE))

        # Seed all three
        await runtime.refresh("ECB")
        await runtime.refresh("FOMC")
        await runtime.refresh("BEA")

        # Failure on ECB
        client.set_response(ecb_url, "Not Found", status=404)
        with pytest.raises(RuntimeError):
            await runtime.refresh("ECB")

        # FOMC and BEA should be unaffected
        assert runtime.get("FOMC") is not None
        assert runtime.get("BEA") is not None
        # ECB should retain old data (since error doesn't replace)
        assert runtime.get("ECB") is not None

    @pytest.mark.asyncio
    async def test_copy_isolation(self) -> None:
        """Mutating returned copy doesn't affect internal cache."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        client.set_response(ecb_url, load_fixture(ECB_FIXTURE))

        await runtime.refresh("ECB")

        # Get copy and mutate it
        got = runtime.get("ECB")
        original_title = got[0]["title"]
        got[0]["title"] = "mutated"
        got.append({"extra": "item"})

        # Internal cache should be unchanged
        got2 = runtime.get("ECB")
        assert got2[0]["title"] == original_title
        assert len(got2) == len(got) - 1  # Extra item not in cache


class TestOfficialCalendarRuntimeFakeClock:
    """Test fake clock behavior (no sleep)."""

    @pytest.mark.asyncio
    async def test_fake_clock_no_sleep(self) -> None:
        """Fake clock advances instantly, no real sleep - deterministic clock checks."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        ecb_url = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
        client.set_response(ecb_url, load_fixture(ECB_FIXTURE))

        # Initial clock
        assert clock() == 1000.0
        await runtime.refresh("ECB")
        # Clock unchanged by refresh
        assert clock() == 1000.0

        # Advance and verify exact values
        clock.advance(30.0)
        assert clock() == 1030.0
        assert runtime.get("ECB") is not None  # Fresh at 30s

        clock.advance(31.0)  # Now at 1061, past 60s TTL
        assert clock() == 1061.0
        assert runtime.get("ECB") is None  # Expired


class TestOfficialCalendarRuntimeFixtures:
    """Verify fixture properties."""

    @pytest.mark.asyncio
    async def test_fomc_unknown_epoch_preserved(self) -> None:
        """FOMC fixture has unknown epoch (None) preserved, not policy yet."""
        client = FakeClient()
        clock = FakeClock(1000.0)
        runtime = OfficialCalendarRuntime(client, ttl_s=60, timeout_s=10, clock=clock)

        fomc_url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
        client.set_response(fomc_url, load_fixture(FOMC_FIXTURE))

        data = await runtime.refresh("FOMC")

        # All FOMC events should have epoch=None (no times in source)
        for event in data:
            assert event["epoch"] is None
            assert event["start_utc"] is None
            assert event["time_status"] == "unknown"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
