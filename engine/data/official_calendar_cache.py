from __future__ import annotations

import time
from copy import deepcopy
from typing import Callable, Awaitable, Hashable


class OfficialCalendarCache:
    """Isolated cache for official calendar data with injected dependencies.

    No HTTP, no persistence, no auto-refresh. Pure in-memory cache with
    explicit TTL and injectable monotonic clock.
    """

    def __init__(
        self,
        ttl_s: int | float,
        clock: Callable[[], float] = time.monotonic,
        *,
        now: Callable[[], float] | None = None,
    ) -> None:
        # Validate TTL: positive finite int/float, not bool
        if isinstance(ttl_s, bool) or not isinstance(ttl_s, (int, float)):
            raise TypeError("ttl_s must be int or float, not bool")
        if not (ttl_s > 0 and ttl_s == ttl_s and ttl_s != float("inf") and ttl_s != float("-inf")):
            raise ValueError("ttl_s must be positive finite number")

        # Validate clock: callable
        # Handle 'now' alias for clock (keyword-only)
        if now is not None and clock is not time.monotonic:
            raise TypeError("cannot specify both 'clock' and 'now'")
        if now is not None:
            clock = now
        if not callable(clock):
            raise TypeError("clock must be callable")

        self._ttl_s = float(ttl_s)
        self._clock = clock
        # Per-key storage: key -> (data, timestamp)
        self._entries: dict[Hashable, tuple[list[dict], float]] = {}

    @property
    def _cache(self) -> list[dict] | None:
        """READONLY compat: return default key data or None."""
        entry = self._entries.get("default")
        return entry[0] if entry is not None else None

    @property
    def _timestamp(self) -> float | None:
        """READONLY compat: return default key timestamp or None."""
        entry = self._entries.get("default")
        return entry[1] if entry is not None else None

    def get(self, *, key: Hashable = "default") -> list[dict] | None:
        """Return a deep copy of cached data if fresh, else None.

        Fresh means 0 <= age < ttl_s. Exact boundary (age == ttl_s) is expired.
        Backwards clock or non-finite clock returns None (fail closed).
        """
        now = self._clock()
        # Fail closed on non-finite or backwards clock
        if not (now == now and now != float("inf") and now != float("-inf")):
            return None
        entry = self._entries.get(key)
        if entry is None:
            return None

        data, timestamp = entry
        if now < timestamp:
            return None

        age = now - timestamp
        if not (0 <= age < self._ttl_s):
            return None

        return deepcopy(data)

    async def refresh(
        self,
        fetch: Callable[[], Awaitable[bytes]],
        parse: Callable[[bytes], list[dict]],
        *,
        key: Hashable = "default",
    ) -> list[dict]:
        """Fetch, parse, validate, and atomically replace cache on success.

        Args:
            fetch: Async callback returning raw payload bytes. Responsible for
                   HTTP raise_for_status. Exceptions propagate.
            parse: Sync callback converting payload to list[dict]. Must return
                   list[dict] (empty list valid), not None.
            key: Cache key (must be hashable). Defaults to "default".

        Returns:
            Deep copy of the newly cached data.

        Raises:
            Any exception from fetch or parse propagates. On failure, cache
            and timestamp are NOT modified.
            TypeError if key is not hashable.
        """
        # Validate key is hashable before fetch
        try:
            hash(key)
        except TypeError:
            raise TypeError("key must be hashable")

        # Fetch - exceptions propagate, no cache modification
        payload = await fetch()

        # Parse - sync, exceptions propagate
        parsed = parse(payload)

        # Validate: must be list of dict, not None
        if not isinstance(parsed, list):
            raise TypeError("parse must return list[dict]")
        for item in parsed:
            if not isinstance(item, dict):
                raise TypeError("parse must return list[dict]")

        # Deep copy for isolation (input isolation)
        cached_copy = deepcopy(parsed)

        # Timestamp AFTER success ONLY, then atomic replace
        now = self._clock()
        # Validate clock on refresh too - fail closed
        if not (now == now and now != float("inf") and now != float("-inf")):
            raise ValueError("clock returned non-finite value")
        # Backwards clock check - fail closed without replace
        existing = self._entries.get(key)
        if existing is not None and now < existing[1]:
            raise ValueError("clock moved backwards")

        self._entries[key] = (cached_copy, now)

        # Return deep copy (output isolation)
        return deepcopy(cached_copy)
