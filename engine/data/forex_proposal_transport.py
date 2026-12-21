"""Read-only demo proposal transport for Deriv forex.

This transport is strictly read-only and does not authenticate or manage credentials.
Caller MUST supply an already-authenticated WS + REST-verified session evidence.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


REQUIRED_ENDPOINT = "wss://api.derivws.com/trading/v1/options/ws/demo"
# issue 8: os 25 pares do recibo publico; fora = invalid_symbol.
ALLOWED_PAIRS = FOREX_UNIVERSE_20261112
ALLOWED_SIDES = frozenset({"CALL", "PUT"})
MAX_RAW_FRAME = 65536
SEND_TIMEOUT = 5.0
RECV_TIMEOUT = 10.0
MAX_REQUESTS = 50  # 25 pares x 2 lados por sessao (issue 8)


class TransportError(Exception):
    """Transport-level error with fixed codes. No raw payload."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class DomainError(Exception):
    """Domain error for proposal validation failures. Fixed codes."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RequestSummary:
    """Metadata summary of last successful request. No raw response, no IDs."""
    symbol: str
    contract_type: str
    latency_s: float


class ReadOnlyDemoProposalTransport:
    """Read-only proposal transport for Deriv demo forex.

    Does NOT authenticate, authorize, or manage credentials.
    Caller MUST provide an already-authenticated websocket and a REST-verified
    session snapshot from the SAME connection (demo WS + REST with OTP).
    This class does NOT perform authentication by itself.

    All fields are copied as primitives at construction; no external dict aliases trusted.
    """

    def __init__(
        self,
        ws: Any,
        verified_account: dict,
        endpoint: str,
        *,
        read_only: str,
        expected_account_id: str,
        clock: Any = time.monotonic,
        max_requests: int = MAX_REQUESTS,
    ) -> None:
        # Strict read_only guard at startup - exact string '1', reject bool/int/None/'0'
        if type(read_only) is not str or read_only != '1':
            raise ValueError("read_only must be exact string '1'")

        # Expected demo account id, derived at runtime by the caller from
        # the Deriv token; never a fixed literal in code. Fail-closed on
        # missing or malformed id (same shape rule as choose()).
        if (type(expected_account_id) is not str or not expected_account_id
                or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',
                                expected_account_id) is None):
            raise ValueError(
                "expected_account_id must be a valid demo account id")

        # Exact endpoint required, no OTP query
        if endpoint != REQUIRED_ENDPOINT:
            raise ValueError(f"endpoint must be exactly {REQUIRED_ENDPOINT}")

        # Verify required account fields from REST-verified snapshot
        # Must have: account_id equal to the injected expected demo
        # account id, account_type demo, currency USD, status active
        # generation positive int, own increment 1
        # Optional is_virtual only int 1 and loginid exact pin if present
        # Required no errors
        if not isinstance(verified_account, dict):
            raise ValueError("verified_account must be dict")

        account_id = verified_account.get("account_id")
        account_type = verified_account.get("account_type")
        currency = verified_account.get("currency")
        status = verified_account.get("status")
        generation = verified_account.get("generation")
        is_virtual = verified_account.get("is_virtual")
        loginid = verified_account.get("loginid")
        errors = verified_account.get("errors")

        if account_id != expected_account_id:
            raise ValueError("wrong_account")
        if account_type != "demo":
            raise ValueError("wrong_account_type")
        if currency != "USD":
            raise ValueError("wrong_currency")
        if status != "active":
            raise ValueError("wrong_status")
        if "error" in verified_account or "errors" in verified_account:
            raise ValueError("account_errors_present")
        if type(generation) is not int or generation <= 0:
            raise ValueError("invalid_generation")

        # Optional is_virtual: if present must be int 1
        if "is_virtual" in verified_account and (type(is_virtual) is not int or is_virtual != 1):
            raise ValueError("invalid_is_virtual")

        # Optional loginid: if present must match exact pin
        if "loginid" in verified_account and loginid != expected_account_id:
            raise ValueError("loginid_mismatch")

        # Copy primitives only - never trust external dict mutable aliases
        if type(max_requests) is not int or not 1 <= max_requests <= MAX_REQUESTS:
            raise ValueError('invalid_request_budget')
        self._read_only = read_only
        self._ws = ws
        self._endpoint = endpoint
        self._account_id = account_id
        self._account_type = account_type
        self._currency = currency
        self._status = status
        self._generation = generation
        self._clock = clock
        self._max_requests = max_requests
        self._request_count = 0
        self._lock = asyncio.Lock()
        self._closed = False
        self._last_summary: RequestSummary | None = None

    @property
    def can_quote(self) -> bool:
        """Whether transport is open and can quote."""
        return not self._closed and self._request_count < self._max_requests

    @property
    def request_count(self) -> int:
        """Number of requests attempted (including failed). No IDs exposed."""
        return self._request_count

    @property
    def last_request_summary(self) -> RequestSummary | None:
        """Metadata of last successful request. None if no successful request yet."""
        return self._last_summary

    def snapshot(self) -> dict | None:
        """Return copy of critical session fields while open.
        Returns None if closed or invalidated.
        """
        if self._closed:
            return None
        return {
            "account_id": self._account_id,
            "account_type": self._account_type,
            "currency": self._currency,
            "status": self._status,
            "endpoint": self._endpoint,
            "generation": self._generation,
        }

    async def __call__(self, request: dict) -> dict:
        """Full request -> full response. Strict read-only guard at ENTRY each call."""
        # Read-only guard at entry - cannot be accidentally switched to write
        if self._read_only != '1' or type(self._read_only) is not str:
            self._closed = True
            raise DomainError('read_only_required')
        if self._closed:
            raise DomainError("session_invalidated")

        if self._request_count >= self._max_requests:
            self._closed = True
            raise DomainError("request_budget_exhausted")

        # Validate request schema EXACTLY - all adapter builder fields
        # proposal=1, amount=1, basis=stake, currency=USD, duration=15, duration_unit=m,
        # underlying_symbol in allowed pairs, side in CALL/PUT, subscribe absent, req_id positive int non-bool
        if not isinstance(request, dict):
            raise DomainError("invalid_request_shape")

        if 'buy' in request:
            raise DomainError('buy_prohibited')
        assert 'buy' not in request
        # Strict field validation
        if type(request.get("proposal")) is not int or request.get("proposal") != 1:
            raise DomainError("invalid_proposal_field")
        if type(request.get("amount")) is not int or request.get("amount") != 1:
            raise DomainError("invalid_amount")
        if request.get("basis") != "stake":
            raise DomainError("invalid_basis")
        if request.get("currency") != "USD":
            raise DomainError("invalid_currency")
        if type(request.get("duration")) is not int or request.get("duration") != 15:
            raise DomainError("invalid_duration")
        if request.get("duration_unit") != "m":
            raise DomainError("invalid_duration_unit")

        symbol = request.get("underlying_symbol")
        if type(symbol) is not str or symbol not in ALLOWED_PAIRS:
            raise DomainError("invalid_symbol")

        side = request.get("contract_type")
        if type(side) is not str or side not in ALLOWED_SIDES:
            raise DomainError("invalid_side")

        req_id = request.get("req_id")
        if type(req_id) is not int or req_id <= 0:
            raise DomainError("invalid_req_id")

        # Prohibit buy/authorize/sell and any unknown keys
        allowed_keys = frozenset({
            "proposal", "amount", "basis", "contract_type", "currency",
            "duration", "duration_unit", "underlying_symbol", "req_id"
        })
        for key in request:
            if key not in allowed_keys:
                raise DomainError("unknown_key")

        # Guard against buy/authorize/sell explicitly
        if "buy" in request:
            raise DomainError("buy_prohibited")

        # Private copy of JSON-encoded validated fields - mutation after entry cannot affect
        outbound = {
            "proposal": 1,
            "amount": 1,
            "basis": "stake",
            "contract_type": side,
            "currency": "USD",
            "duration": 15,
            "duration_unit": "m",
            "underlying_symbol": symbol,
            "req_id": req_id,
        }

        # Serialize calls with asyncio.Lock for correlation no overlap
        async with self._lock:
            if self._closed:
                raise DomainError('session_invalidated')
            if self._request_count >= self._max_requests:
                self._closed = True
                raise DomainError('request_budget_exhausted')
            # Increment attempt count
            self._request_count += 1

            start_mono = self._now()
            if type(start_mono) not in (int, float) or not math.isfinite(start_mono) or start_mono <= 0:
                self._closed = True
                raise DomainError("clock_error")

            try:
                # Send with timeout
                try:
                    await asyncio.wait_for(self._ws.send(json.dumps(outbound)), timeout=SEND_TIMEOUT)
                except asyncio.TimeoutError:
                    self._closed = True
                    raise DomainError("send_timeout") from None
                except asyncio.CancelledError:
                    self._closed = True
                    raise
                except Exception:
                    self._closed = True
                    raise DomainError("send_error") from None

                # Receive with timeout
                try:
                    raw = await asyncio.wait_for(self._ws.recv(), timeout=RECV_TIMEOUT)
                except asyncio.TimeoutError:
                    self._closed = True
                    raise DomainError("recv_timeout") from None
                except asyncio.CancelledError:
                    self._closed = True
                    raise
                except Exception:
                    self._closed = True
                    raise DomainError("recv_error") from None

            except DomainError:
                raise
            except asyncio.CancelledError:
                self._closed = True
                raise
            except Exception:
                self._closed = True
                raise DomainError("transport_error") from None

            # Validate raw frame size
            if type(raw) not in (str, bytes):
                self._closed = True
                raise DomainError('invalid_frame')
            try:
                raw_bytes = raw if type(raw) is bytes else raw.encode('utf-8')
            except Exception:
                self._closed = True
                raise DomainError('invalid_frame') from None
            if len(raw_bytes) > MAX_RAW_FRAME:
                self._closed = True
                raise DomainError("frame_too_large")

            # Parse JSON with duplicate key / non-finite rejection
            try:
                # Use object_pairs_hook to detect duplicate keys
                def check_duplicates(pairs):
                    seen = set()
                    for k, v in pairs:
                        if k in seen:
                            raise ValueError("duplicate_json_key")
                        seen.add(k)
                    return dict(pairs)

                def reject_constant(value):
                    raise ValueError('nonfinite_json')
                response = json.loads(raw, object_pairs_hook=check_duplicates, parse_constant=reject_constant)
            except ValueError as e:
                if "duplicate_json_key" in str(e):
                    self._closed = True
                    raise DomainError("duplicate_json_key") from None
                self._closed = True
                raise DomainError("invalid_json") from None
            except json.JSONDecodeError:
                self._closed = True
                raise DomainError("invalid_json") from None

            if not isinstance(response, dict):
                self._closed = True
                raise DomainError("invalid_response_shape")

            # Check for error/errors envelope - invalidate on presence
            if "error" in response or "errors" in response:
                self._closed = True
                raise DomainError("proposal_error")

            # Correlate msg_type == proposal, req_id exact match, optional echo exact
            if response.get("msg_type") != "proposal":
                self._closed = True
                raise DomainError("wrong_msg_type")

            resp_req_id = response.get("req_id")
            if type(resp_req_id) is not int or resp_req_id != req_id:
                self._closed = True
                raise DomainError("req_id_mismatch")

            # Optional echo_req: if present must exactly equal outbound request
            if "echo_req" in response:
                if response["echo_req"] != outbound:
                    self._closed = True
                    raise DomainError("echo_mismatch")

            # Capture receipt latency - clock finite monotonic positive
            end_mono = self._now()
            if type(end_mono) not in (int, float) or not math.isfinite(end_mono) or end_mono <= 0:
                self._closed = True
                raise DomainError("clock_error")

            latency = end_mono - start_mono
            if not math.isfinite(latency) or latency < 0:
                self._closed = True
                raise DomainError("clock_error")

            # Store last request summary (allowlist only: symbol, contract_type, latency_s)
            self._last_summary = RequestSummary(
                symbol=symbol,
                contract_type=side,
                latency_s=latency,
            )

            return response

    def _now(self):
        try:
            value = self._clock()
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError('invalid_clock')
            return value
        except Exception:
            self._closed = True
            raise DomainError('clock_error') from None

    async def close(self) -> None:
        """Close transport - invalidate snapshot, optionally close own injected WS.
        Does NOT disconnect external system or close unrelated socket unless
        caller owns the WS explicitly.
        """
        # Invalidate snapshot by incrementing generation
        self._generation += 1
        self._closed = True
        # Note: We do NOT close the injected WS here - caller owns it
        # This is minimal invalidate only
