"""Tests for OfficialCalendarCache - isolated cache with injected dependencies."""

import asyncio
import time
from copy import deepcopy
from typing import Callable, Awaitable

import pytest

from engine.data.official_calendar_cache import OfficialCalendarCache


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


async def fake_fetch_ok(payload: bytes = b'[{"event": "test"}]') -> bytes:
    """Successful fake fetch."""
    return payload


async def fake_fetch_error() -> bytes:
    """Failing fake fetch."""
    raise RuntimeError("fetch failed")


def fake_parse_ok(payload: bytes) -> list[dict]:
    """Successful fake parse."""
    import json
    return json.loads(payload)


def fake_parse_error(payload: bytes) -> list[dict]:
    """Failing fake parse."""
    raise ValueError("parse failed")


def fake_parse_none(payload: bytes) -> list[dict] | None:
    """Parse returning None (invalid)."""
    return None


def fake_parse_not_list(payload: bytes) -> list:
    """Parse returning non-list (invalid)."""
    return "not a list"


class TestOfficialCalendarCacheInitialization:
    """Test cache initialization and validation."""

    def test_valid_ttl_int(self) -> None:
        cache = OfficialCalendarCache(ttl_s=60)
        assert cache._ttl_s == 60.0

    def test_valid_ttl_float(self) -> None:
        cache = OfficialCalendarCache(ttl_s=60.5)
        assert cache._ttl_s == 60.5

    def test_ttl_zero_invalid(self) -> None:
        with pytest.raises(ValueError):
            OfficialCalendarCache(ttl_s=0)

    def test_ttl_negative_invalid(self) -> None:
        with pytest.raises(ValueError):
            OfficialCalendarCache(ttl_s=-1)

    def test_ttl_nan_invalid(self) -> None:
        with pytest.raises(ValueError):
            OfficialCalendarCache(ttl_s=float("nan"))

    def test_ttl_inf_invalid(self) -> None:
        with pytest.raises(ValueError):
            OfficialCalendarCache(ttl_s=float("inf"))

    def test_ttl_neg_inf_invalid(self) -> None:
        with pytest.raises(ValueError):
            OfficialCalendarCache(ttl_s=float("-inf"))

    def test_ttl_bool_invalid(self) -> None:
        with pytest.raises(TypeError):
            OfficialCalendarCache(ttl_s=True)  # type: ignore

    def test_ttl_string_invalid(self) -> None:
        with pytest.raises(TypeError):
            OfficialCalendarCache(ttl_s="60")  # type: ignore

    def test_clock_callable_valid(self) -> None:
        clock = FakeClock()
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)
        assert cache._clock is clock

    def test_clock_not_callable_invalid(self) -> None:
        with pytest.raises(TypeError):
            OfficialCalendarCache(ttl_s=60, clock="not callable")  # type: ignore

    def test_default_clock_is_monotonic(self) -> None:
        cache = OfficialCalendarCache(ttl_s=60)
        assert cache._clock is time.monotonic


class TestOfficialCalendarCacheGet:
    """Test get() behavior."""

    def test_initial_get_returns_none(self) -> None:
        cache = OfficialCalendarCache(ttl_s=60)
        assert cache.get() is None

    def test_get_after_successful_refresh_returns_copy(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            data = await cache.refresh(fake_fetch_ok, fake_parse_ok)
            assert data == [{"event": "test"}]

            # Get should return deep copy
            got = cache.get()
            assert got == [{"event": "test"}]
            assert got is not data  # Different object
            assert got is not cache._cache  # Different from internal

        asyncio.run(run())

    def test_get_fresh_within_ttl(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            clock.advance(30)  # Well within TTL
            got = cache.get()
            assert got == [{"event": "test"}]

        asyncio.run(run())

    def test_get_just_before_ttl_expired(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            clock.advance(59.999)  # Just before TTL
            got = cache.get()
            assert got == [{"event": "test"}]

        asyncio.run(run())

    def test_get_exact_ttl_boundary_expired(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            clock.advance(60.0)  # Exact TTL boundary - expired
            got = cache.get()
            assert got is None

        asyncio.run(run())

    def test_get_beyond_ttl_expired(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            clock.advance(61.0)  # Beyond TTL
            got = cache.get()
            assert got is None

        asyncio.run(run())

    def test_get_after_fetch_error_returns_none(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            # First fetch fails
            with pytest.raises(RuntimeError):
                await cache.refresh(fake_fetch_error, fake_parse_ok)

            # Cache should still be None
            assert cache.get() is None

        asyncio.run(run())

    def test_get_after_parser_error_returns_none(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            # First parse fails
            with pytest.raises(ValueError):
                await cache.refresh(fake_fetch_ok, fake_parse_error)

            # Cache should still be None
            assert cache.get() is None

        asyncio.run(run())

    def test_expired_then_fetch_error_does_not_revive(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            # Successful refresh
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            # Expire
            clock.advance(61.0)
            assert cache.get() is None

            # Fetch error after expiry
            with pytest.raises(RuntimeError):
                await cache.refresh(fake_fetch_error, fake_parse_ok)

            # Still None
            assert cache.get() is None

        asyncio.run(run())

    def test_expired_then_parser_error_does_not_revive(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            # Successful refresh
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            # Expire
            clock.advance(61.0)
            assert cache.get() is None

            # Parser error after expiry
            with pytest.raises(ValueError):
                await cache.refresh(fake_fetch_ok, fake_parse_error)

            # Still None
            assert cache.get() is None

        asyncio.run(run())

    def test_fresh_error_leaves_old_cache_until_original_ttl(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            # Successful refresh
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            # Advance but still within TTL
            clock.advance(30.0)
            old_data = cache.get()
            assert old_data == [{"event": "test"}]

            # Fetch error while still fresh
            with pytest.raises(RuntimeError):
                await cache.refresh(fake_fetch_error, fake_parse_ok)

            # Old cache should still be available (until original TTL expires)
            still_good = cache.get()
            assert still_good == [{"event": "test"}]

            # Advance past original TTL
            clock.advance(31.0)  # Total 61 > 60
            assert cache.get() is None

        asyncio.run(run())

    def test_first_fetch_error_remains_none(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            with pytest.raises(RuntimeError):
                await cache.refresh(fake_fetch_error, fake_parse_ok)

            assert cache.get() is None
            assert cache._cache is None
            assert cache._timestamp is None

        asyncio.run(run())

    def test_success_replaces_and_renews(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            # First success
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            first_timestamp = cache._timestamp

            # Advance a bit
            clock.advance(10.0)

            # Second success with different data
            async def fetch_v2() -> bytes:
                return b'[{"event": "v2"}]'

            await cache.refresh(fetch_v2, fake_parse_ok)
            second_timestamp = cache._timestamp

            # Timestamp should be renewed
            assert second_timestamp > first_timestamp
            assert cache.get() == [{"event": "v2"}]

        asyncio.run(run())

    def test_parse_none_invalid_no_advance(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            first_timestamp = cache._timestamp

            # Parse returns None - should fail validation
            with pytest.raises(TypeError):
                await cache.refresh(fake_fetch_ok, fake_parse_none)

            # Timestamp should not advance
            assert cache._timestamp == first_timestamp
            assert cache.get() == [{"event": "test"}]

        asyncio.run(run())

    def test_parse_not_list_invalid_no_advance(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            first_timestamp = cache._timestamp

            # Parse returns non-list - should fail validation
            with pytest.raises(TypeError):
                await cache.refresh(fake_fetch_ok, fake_parse_not_list)

            # Timestamp should not advance
            assert cache._timestamp == first_timestamp
            assert cache.get() == [{"event": "test"}]

        asyncio.run(run())

    def test_deep_nested_mutation_input_isolation(self) -> None:
        """Test that mutations to parsed data after refresh don't affect cache."""
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        # Payload with nested mutable structure
        nested_payload = b'[{"event": "test", "data": {"nested": [1, 2, 3]}}]'

        async def fetch_nested() -> bytes:
            return nested_payload

        async def run() -> None:
            # Parse the data (simulating what parse() does)
            import json
            parsed = json.loads(nested_payload)

            # Refresh with the parsed data
            await cache.refresh(fetch_nested, fake_parse_ok)

            # Now mutate the ORIGINAL parsed data (input isolation test)
            parsed[0]["data"]["nested"].append(999)

            # Cache should be unaffected - get() returns unmutated copy
            got = cache.get()
            assert got[0]["data"]["nested"] == [1, 2, 3]

        asyncio.run(run())

    def test_deep_nested_mutation_output_isolation(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)

            # Get copy and mutate it
            got = cache.get()
            got[0]["event"] = "mutated"
            got.append({"event": "extra"})

            # Internal cache should be unchanged
            assert cache._cache[0]["event"] == "test"
            assert len(cache._cache) == 1

            # Next get should be fresh copy
            got2 = cache.get()
            assert got2[0]["event"] == "test"
            assert len(got2) == 1

        asyncio.run(run())

    def test_empty_list_valid_success(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def fetch_empty() -> bytes:
            return b"[]"

        async def run() -> None:
            data = await cache.refresh(fetch_empty, fake_parse_ok)
            assert data == []
            got = cache.get()
            assert got == []

        asyncio.run(run())

    def test_backwards_clock_get_returns_none(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            # Clock goes backwards
            clock.set(999.0)
            assert cache.get() is None

        asyncio.run(run())

    def test_non_finite_clock_get_returns_none(self) -> None:
        class BadClock:
            def __call__(self) -> float:
                return float("nan")

        cache = OfficialCalendarCache(ttl_s=60, clock=BadClock())
        assert cache.get() is None

    def test_backwards_clock_refresh_raises_without_replace(self) -> None:
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            first_timestamp = cache._timestamp

            # Set clock backwards
            clock.set(999.0)

            # Refresh should raise and not replace cache
            with pytest.raises(ValueError):
                async def fetch_v2() -> bytes:
                    return b'[{"event": "v2"}]'
                await cache.refresh(fetch_v2, fake_parse_ok)

            # Cache should be unchanged (but get() returns None due to backwards clock)
            assert cache._timestamp == first_timestamp
            # After backwards clock, get() returns None (fail closed)
            # But internal cache data should still be there
            assert cache._cache == [{"event": "test"}]

        asyncio.run(run())

    def test_non_finite_clock_refresh_raises_without_replace(self) -> None:
        class BadClock:
            def __call__(self) -> float:
                return float("inf")

        cache = OfficialCalendarCache(ttl_s=60, clock=BadClock())

        async def run() -> None:
            with pytest.raises(ValueError):
                await cache.refresh(fake_fetch_ok, fake_parse_ok)

            assert cache._cache is None
            assert cache._timestamp is None

        asyncio.run(run())


class TestOfficialCalendarCacheKeyIsolation:
    """Test per-key isolation and new keyword-only now parameter."""

    def test_key_a_b_data_isolated(self) -> None:
        """Key A and B store independent data."""
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            async def fetch_a() -> bytes:
                return b'[{"key": "A"}]'

            async def fetch_b() -> bytes:
                return b'[{"key": "B"}]'

            await cache.refresh(fetch_a, fake_parse_ok, key="A")
            await cache.refresh(fetch_b, fake_parse_ok, key="B")

            assert cache.get(key="A") == [{"key": "A"}]
            assert cache.get(key="B") == [{"key": "B"}]
            # Mutating A's returned copy doesn't affect B
            a_copy = cache.get(key="A")
            a_copy[0]["key"] = "mutated"
            assert cache.get(key="A") == [{"key": "A"}]
            assert cache.get(key="B") == [{"key": "B"}]

        asyncio.run(run())

    def test_key_a_b_independent_expiry(self) -> None:
        """Key A and B expire independently."""
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            async def fetch_a() -> bytes:
                return b'[{"key": "A"}]'

            async def fetch_b() -> bytes:
                return b'[{"key": "B"}]'

            await cache.refresh(fetch_a, fake_parse_ok, key="A")
            # Advance clock so B gets a later timestamp
            clock.advance(10.0)
            await cache.refresh(fetch_b, fake_parse_ok, key="B")

            # Advance past TTL for A only (A at 1000, B at 1010)
            clock.advance(51.0)  # Now at 1061, A expired (age 61), B fresh (age 51)
            assert cache.get(key="A") is None
            assert cache.get(key="B") == [{"key": "B"}]

            # Advance more, B expires too
            clock.advance(10.0)  # Now at 1071, B age 61 > 60
            assert cache.get(key="B") is None

        asyncio.run(run())

    def test_failure_a_cannot_renew_b(self) -> None:
        """Fetch failure for key A does not affect key B's cached data."""
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            async def fetch_a() -> bytes:
                return b'[{"key": "A"}]'

            async def fetch_b() -> bytes:
                return b'[{"key": "B"}]'

            async def fetch_fail() -> bytes:
                raise RuntimeError("fetch failed")

            # Seed both keys
            await cache.refresh(fetch_a, fake_parse_ok, key="A")
            await cache.refresh(fetch_b, fake_parse_ok, key="B")

            # Failure on A
            with pytest.raises(RuntimeError):
                await cache.refresh(fetch_fail, fake_parse_ok, key="A")

            # B should be unaffected
            assert cache.get(key="A") == [{"key": "A"}]
            assert cache.get(key="B") == [{"key": "B"}]

        asyncio.run(run())

    def test_unknown_key_returns_none(self) -> None:
        """Getting unknown key returns None (no auto-vivification)."""
        clock = FakeClock(1000.0)
        cache = OfficialCalendarCache(ttl_s=60, clock=clock)

        async def run() -> None:
            async def fetch_a() -> bytes:
                return b'[{"key": "A"}]'

            await cache.refresh(fetch_a, fake_parse_ok, key="A")

            assert cache.get(key="unknown") is None
            assert cache.get(key="A") == [{"key": "A"}]

        asyncio.run(run())

    def test_now_fake_clock_no_sleep(self) -> None:
        """Keyword-only 'now' parameter works as clock alias without sleep."""
        clock = FakeClock(1000.0)
        # Use 'now' as keyword-only alias
        cache = OfficialCalendarCache(ttl_s=60, now=clock)

        async def run() -> None:
            await cache.refresh(fake_fetch_ok, fake_parse_ok)
            assert cache.get() == [{"event": "test"}]

            clock.advance(30)
            assert cache.get() == [{"event": "test"}]

            clock.advance(31)  # Past TTL
            assert cache.get() is None

        asyncio.run(run())

    def test_clock_and_now_conflict_raises(self) -> None:
        """Specifying both 'clock' and 'now' raises TypeError."""
        clock = FakeClock(1000.0)
        another_clock = FakeClock(2000.0)

        with pytest.raises(TypeError, match="cannot specify both"):
            OfficialCalendarCache(ttl_s=60, clock=clock, now=another_clock)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
