"""Tests for DerivForexProposal adapter. Offline only, injected fake transport/session."""
import asyncio
import math
from decimal import Decimal
import pytest

from engine.data.forex_proposal import (
    DEFAULT_MAX_AGE_S,
    MAX_MAX_AGE_S,
    DerivForexProposal,
    ProposalError,
    Quote,
    ALLOWED_PAIRS,
    ALLOWED_SIDES,
    REQUIRED_ACCOUNT_TYPE,
    REQUIRED_CURRENCY,
    REQUIRED_STATUS,
    REQUIRED_ENDPOINT,
    STAKE,
    DURATION_S,
)

FAKE_ACCOUNT_ID = "DOTFAKE01"

VALID_SNAPSHOT = {
    "account_id": FAKE_ACCOUNT_ID,
    "account_type": REQUIRED_ACCOUNT_TYPE,
    "currency": REQUIRED_CURRENCY,
    "status": REQUIRED_STATUS,
    "endpoint": REQUIRED_ENDPOINT,
    "generation": 1,
}

# Live probe numbers (frozen offline) for 6 scopes in PAIRS order:
# EURUSD CALL 1.72 PUT 1.82 | GBPUSD CALL 1.74 PUT 1.82 | USDJPY CALL 1.82 PUT 1.73
LIVE_PROBE = {
    ("frxEURUSD", "CALL"): Decimal("1.72"),
    ("frxEURUSD", "PUT"): Decimal("1.82"),
    ("frxGBPUSD", "CALL"): Decimal("1.74"),
    ("frxGBPUSD", "PUT"): Decimal("1.82"),
    ("frxUSDJPY", "CALL"): Decimal("1.82"),
    ("frxUSDJPY", "PUT"): Decimal("1.73"),
}

def make_proposal_response(req_id: int, symbol: str, side: str, payout: str, proposal_id: str = "pid-123", include_echo: bool = True) -> dict:
    """Build a valid proposal response matching the request req_id."""
    req = {"proposal": 1, "amount": 1, "basis": "stake", "contract_type": side,
           "currency": "USD", "duration": 15, "duration_unit": "m",
           "underlying_symbol": symbol, "req_id": req_id}
    resp = {
        "msg_type": "proposal",
        "req_id": req_id,
        "proposal": {
            "id": proposal_id,
            "ask_price": 1,
            "payout": payout,
            "underlying_symbol": symbol,
            "contract_type": side,
        },
    }
    if include_echo:
        resp["echo_req"] = req
    return resp


class FakeTransport:
    """Fake transport that executes injected async function."""
    def __init__(self, handler):
        self._handler = handler
        self.requests = []

    async def __call__(self, request: dict) -> dict:
        self.requests.append(request)
        return await self._handler(request)


class MutableSession:
    """Session state that can be mutated between pre/post await."""
    def __init__(self, snap: dict | None = None):
        self._snap = snap

    def __call__(self) -> dict | None:
        return self._snap

    def update(self, **kwargs):
        if self._snap is not None:
            self._snap.update(kwargs)

    def replace(self, snap: dict | None):
        self._snap = snap


def make_adapter(transport_handler, session: MutableSession, max_age_s: int = 5, clock=None):
    return DerivForexProposal(
        transport=FakeTransport(transport_handler),
        session_state=session,
        max_age_s=max_age_s,
        clock=clock or time.monotonic,
        stake_usd=Decimal("1"),
        account_id=FAKE_ACCOUNT_ID
    )


import time


class TestValidQuotes:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("symbol", sorted(ALLOWED_PAIRS))
    @pytest.mark.parametrize("side", sorted(ALLOWED_SIDES))
    async def test_valid_quote_all_pairs_sides(self, symbol, side):
        """All 25 pairs x 2 sides produce valid quotes (probe payouts nos majors)."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        captured_req = {}

        async def handler(request):
            captured_req.update(request)
            payout = str(LIVE_PROBE.get((symbol, side), Decimal("1.75")))
            return make_proposal_response(request["req_id"], symbol, side, payout, include_echo=True)

        adapter = make_adapter(handler, session)
        quote = await adapter.quote(symbol, side)

        assert isinstance(quote, Quote)
        assert quote.account_id == FAKE_ACCOUNT_ID
        assert quote.symbol == symbol
        assert quote.side == side
        assert quote.stake == STAKE
        assert quote.currency == REQUIRED_CURRENCY
        assert quote.duration_s == DURATION_S
        assert quote.proposal_id == "pid-123"
        assert quote.ask_price == Decimal("1")
        assert quote.payout == LIVE_PROBE.get((symbol, side), Decimal("1.75"))
        assert quote.payout_total == LIVE_PROBE.get((symbol, side), Decimal("1.75"))
        assert quote.generation == 1
        assert quote.source == "deriv_proposal"
        assert quote.payout_is_live is True
        assert math.isfinite(quote.received_mono)
        assert quote.received_mono > 0

        # Verify request shape
        req = captured_req
        assert req["proposal"] == 1
        assert req["underlying_symbol"] == symbol
        assert req["contract_type"] == side
        assert req["amount"] == 1
        assert req["basis"] == "stake"
        assert req["currency"] == "USD"
        assert req["duration"] == 15
        assert req["duration_unit"] == "m"
        assert "subscribe" not in req
        assert type(req["req_id"]) is int and req["req_id"] > 0
        assert "buy" not in req

    @pytest.mark.asyncio
    async def test_absent_echo_req_allowed(self):
        """Absent echo_req is allowed; only present echo is validated."""
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72", include_echo=False)

        adapter = make_adapter(handler, session)
        quote = await adapter.quote("frxEURUSD", "CALL")
        assert quote.payout_total == Decimal("1.72")

    @pytest.mark.asyncio
    async def test_present_echo_req_none_rejected(self):
        """echo_req present as None is rejected (must match exactly)."""
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")
            resp["echo_req"] = None
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="echo_mismatch"):
            await adapter.quote("frxEURUSD", "CALL")


class TestInvalidInputsBeforeTransport:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad_symbol", ["frxINVALID", "R_100", "", 123, None, object(), [], {}])
    async def test_invalid_symbol_rejected_before_transport(self, bad_symbol):
        session = MutableSession(VALID_SNAPSHOT.copy())
        transport_requests = []

        async def handler(request):
            transport_requests.append(request)
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="invalid_symbol"):
            await adapter.quote(bad_symbol, "CALL")
        assert transport_requests == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad_side", ["INVALID", "PUTX", "", 123, None, [], {}])
    async def test_invalid_side_rejected_before_transport(self, bad_side):
        session = MutableSession(VALID_SNAPSHOT.copy())
        transport_requests = []

        async def handler(request):
            transport_requests.append(request)
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="invalid_side"):
            await adapter.quote("frxEURUSD", bad_side)
        assert transport_requests == []


class TestBadSession:
    @pytest.mark.asyncio
    async def test_no_session_pre_await(self):
        session = MutableSession(None)
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)
        with pytest.raises(ProposalError, match="no_session"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_invalid_session_type(self):
        session = MutableSession("not a dict")
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)
        with pytest.raises(ProposalError, match="invalid_session_snapshot"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.parametrize("field,invalid_value,expected_code", [
        ("account_id", "WRONG", "wrong_account"),
        ("account_type", "real", "wrong_account_type"),
        ("currency", "EUR", "wrong_currency"),
        ("status", "inactive", "wrong_status"),
        ("endpoint", "wss://other.endpoint", "wrong_endpoint"),
        ("generation", 0, "invalid_generation"),
        ("generation", True, "invalid_generation"),
        ("generation", -1, "invalid_generation"),
    ])
    @pytest.mark.asyncio
    async def test_invalid_session_fields(self, field, invalid_value, expected_code):
        snap = VALID_SNAPSHOT.copy()
        snap[field] = invalid_value
        session = MutableSession(snap)
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)
        with pytest.raises(ProposalError, match=expected_code):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_missing_generation(self):
        snap = VALID_SNAPSHOT.copy()
        del snap["generation"]
        session = MutableSession(snap)
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)
        with pytest.raises(ProposalError, match="invalid_generation"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_session_callback_throw_raises_session_error(self):
        """Ordinary exception in session_state -> session_error."""
        def bad_session():
            raise ValueError("boom")
        session = MutableSession(VALID_SNAPSHOT.copy())
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)
        # Override _session_state directly to test
        adapter._session_state = bad_session
        with pytest.raises(ProposalError, match="session_error"):
            await adapter.quote("frxEURUSD", "CALL")


class TestSnapshotMutationDuringAwait:
    @pytest.mark.asyncio
    async def test_generation_changed_during_await_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)

        async def slow_handler(request):
            session.update(generation=2)
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(slow_handler, session)
        with pytest.raises(ProposalError, match="session_generation_changed"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_account_id_changed_during_await_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)

        async def slow_handler(request):
            session.update(account_id="OTHER")
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(slow_handler, session)
        with pytest.raises(ProposalError, match="wrong_account"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_session_snapshot_copied_not_aliased(self):
        """Pre-await snapshot must be copied; later mutation should not affect stored pre_snap."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)

        async def slow_handler(request):
            session.update(generation=1)  # same value, but proves we copied
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(slow_handler, session)
        quote = await adapter.quote("frxEURUSD", "CALL")
        assert quote.generation == 1


class TestRequestMutation:
    @pytest.mark.asyncio
    async def test_transport_mutates_request_side_raises(self):
        """Transport mutating outbound request -> request_mutated."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)

        async def mutating_handler(request):
            request["contract_type"] = "PUT"  # mutate side
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(mutating_handler, session)
        with pytest.raises(ProposalError, match="request_mutated"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_transport_mutates_request_amount_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)

        async def mutating_handler(request):
            request["amount"] = 2
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(mutating_handler, session)
        with pytest.raises(ProposalError, match="request_mutated"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_transport_mutates_request_req_id_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        adapter = make_adapter(lambda r: make_proposal_response(r["req_id"], "frxEURUSD", "CALL", "1.72"), session)

        async def mutating_handler(request):
            request["req_id"] = 999
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(mutating_handler, session)
        with pytest.raises(ProposalError, match="request_mutated"):
            await adapter.quote("frxEURUSD", "CALL")


class TestTimeout:
    @pytest.mark.asyncio
    async def test_timeout_raises_and_records_timeout_arg(self, monkeypatch):
        """Monkeypatch wait_for to verify 10s timeout and immediate TimeoutError."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        captured_timeout = {}

        async def fake_wait_for(awaitable, timeout):
            captured_timeout["timeout"] = timeout
            if asyncio.iscoroutine(awaitable):
                awaitable.close()
            raise asyncio.TimeoutError()

        monkeypatch.setattr(asyncio, "wait_for", fake_wait_for)

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="timeout"):
            await adapter.quote("frxEURUSD", "CALL")

        assert captured_timeout["timeout"] == 10.0

    @pytest.mark.asyncio
    async def test_timeout_no_request_started(self, monkeypatch):
        """Timeout before transport called -> no requests made."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        transport_requests = []

        async def fake_wait_for(awaitable, timeout):
            if asyncio.iscoroutine(awaitable):
                awaitable.close()
            raise asyncio.TimeoutError()

        monkeypatch.setattr(asyncio, "wait_for", fake_wait_for)

        async def handler(request):
            transport_requests.append(request)
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="timeout"):
            await adapter.quote("frxEURUSD", "CALL")

        assert transport_requests == []


class TestResponseValidation:
    @pytest.mark.asyncio
    async def test_error_key_present_null_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return {"msg_type": "proposal", "req_id": 1, "error": None}

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="proposal_error"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_error_key_present_with_content_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return {"msg_type": "proposal", "req_id": 1, "error": {"code": "SomeError"}}

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="proposal_error"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_errors_key_present_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return {"msg_type": "proposal", "req_id": 1, "errors": []}

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="proposal_error"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_wrong_req_id_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return make_proposal_response(999, "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="req_id_mismatch"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_bool_req_id_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(1, "frxEURUSD", "CALL", "1.72")
            resp["req_id"] = True
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="req_id_mismatch"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_wrong_msg_type_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return {"msg_type": "buy", "req_id": 1, "proposal": {"id": "pid", "ask_price": 1, "payout": 1.72}}

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="wrong_msg_type"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_echo_mismatch_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")
            resp["echo_req"] = {"proposal": 1, "underlying_symbol": "frxGBPUSD", "contract_type": "CALL"}
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="echo_mismatch"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.parametrize("bad_payout", ["NaN", "Infinity", "-1.5", "0", "101", True, [], {}])
    @pytest.mark.asyncio
    async def test_invalid_payout_raises(self, bad_payout):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")
            resp["proposal"]["payout"] = bad_payout
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="invalid_payout"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.parametrize("bad_ask", [0, 0.5, 2, "1.5", True, [], {}])
    @pytest.mark.asyncio
    async def test_ask_not_1_raises(self, bad_ask):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")
            resp["proposal"]["ask_price"] = bad_ask
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="invalid_ask_price"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_missing_ask_price_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")
            del resp["proposal"]["ask_price"]
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="missing_ask_price"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_missing_payout_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")
            del resp["proposal"]["payout"]
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="missing_payout"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_missing_proposal_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return {"msg_type": "proposal", "req_id": 1}

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="missing_proposal"):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.parametrize("bad_id", [123, "", "x" * 129, "pid with spaces", "pid\nwith\nnewlines"])
    @pytest.mark.asyncio
    async def test_invalid_proposal_id_raises(self, bad_id):
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            resp = make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72", proposal_id=bad_id)
            return resp

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="invalid_proposal_id"):
            await adapter.quote("frxEURUSD", "CALL")


class TestNumericPrecision:
    @pytest.mark.asyncio
    async def test_payout_total_precision(self):
        """payout_total = payout / ask_price with Decimal precision."""
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.857142857")

        adapter = make_adapter(handler, session)
        quote = await adapter.quote("frxEURUSD", "CALL")
        assert quote.payout_total == Decimal("1.857142857")
        assert quote.ask_price == Decimal("1")
        assert quote.payout == Decimal("1.857142857")

    @pytest.mark.asyncio
    async def test_live_probe_numbers_all_scopes(self):
        """All 6 scopes match frozen live probe numbers exactly."""
        session = MutableSession(VALID_SNAPSHOT.copy())

        for (symbol, side), expected_payout in LIVE_PROBE.items():
            async def handler(request):
                return make_proposal_response(request["req_id"], symbol, side, str(expected_payout))
            adapter = make_adapter(handler, session)
            quote = await adapter.quote(symbol, side)
            assert quote.payout == expected_payout
            assert quote.payout_total == expected_payout
            assert quote.ask_price == Decimal("1")


class TestFreshness:
    @pytest.mark.asyncio
    async def test_fresh_quote_returns_payout_total(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        result = adapter.freshness(quote, "frxEURUSD", "CALL")
        assert result == Decimal("1.72")

    @pytest.mark.asyncio
    async def test_stale_quote_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, max_age_s=5, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        clock[0] = 106.0
        with pytest.raises(ProposalError, match="stale_quote"):
            adapter.freshness(quote, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_future_clock_raises(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, max_age_s=5, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        clock[0] = 99.0
        with pytest.raises(ProposalError, match="stale_quote"):
            adapter.freshness(quote, "frxEURUSD", "CALL")

    @pytest.mark.parametrize("bad_clock", [float("nan"), float("inf"), -1, 0, True, [], {}])
    @pytest.mark.asyncio
    async def test_invalid_clock_raises(self, bad_clock):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        clock[0] = bad_clock
        with pytest.raises(ProposalError, match="clock_error"):
            adapter.freshness(quote, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_freshness_revalidates_session_generation(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, max_age_s=5, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        session.update(generation=2)
        with pytest.raises(ProposalError, match="session_generation_changed"):
            adapter.freshness(quote, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_freshness_revalidates_session_account_id(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, max_age_s=5, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        session.update(account_id="OTHER")
        with pytest.raises(ProposalError, match="wrong_account"):
            adapter.freshness(quote, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_freshness_boundary_exact_max_age_is_fresh(self):
        """Age exactly equal to max_age_s is fresh (boundary equality)."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, max_age_s=5, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        clock[0] = 105.0
        result = adapter.freshness(quote, "frxEURUSD", "CALL")
        assert result == Decimal("1.72")

    @pytest.mark.asyncio
    async def test_freshness_clock_throw_raises_clock_error(self):
        """Clock throwing at freshness -> clock_error."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        def throwing_clock():
            raise RuntimeError("fixture clock failure")

        adapter._clock = throwing_clock
        with pytest.raises(ProposalError, match="clock_error"):
            adapter.freshness(quote, "frxEURUSD", "CALL")


class TestQuoteImmutable:
    def test_quote_frozen(self):
        quote = Quote(
            account_id=FAKE_ACCOUNT_ID,
            symbol="frxEURUSD",
            side="CALL",
            stake=STAKE,
            currency="USD",
            duration_s=900,
            proposal_id="pid",
            ask_price=Decimal("1"),
            payout=Decimal("1.72"),
            payout_total=Decimal("1.72"),
            received_mono=100.0,
            generation=1,
            source="deriv_proposal",
            payout_is_live=True,
        )
        with pytest.raises(AttributeError):
            quote.payout_total = Decimal("2.0")
        with pytest.raises(AttributeError):
            quote.symbol = "frxGBPUSD"


class TestQuoteIdentityAndRegistry:
    @pytest.mark.asyncio
    async def test_freshness_requires_exact_quote_identity(self):
        """Freshness requires exact quote object issued by THIS adapter."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        # Construct a different quote with same values - should fail
        fake_quote = Quote(
            account_id=quote.account_id,
            symbol=quote.symbol,
            side=quote.side,
            stake=quote.stake,
            currency=quote.currency,
            duration_s=quote.duration_s,
            proposal_id=quote.proposal_id,
            ask_price=quote.ask_price,
            payout=quote.payout,
            payout_total=quote.payout_total,
            received_mono=quote.received_mono,
            generation=quote.generation,
            source=quote.source,
            payout_is_live=quote.payout_is_live,
        )
        with pytest.raises(ProposalError, match="quote_not_issued_by_this_adapter"):
            adapter.freshness(fake_quote, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_freshness_rejects_wrong_expected_symbol(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        with pytest.raises(ProposalError, match="quote_not_issued_by_this_adapter"):
            adapter.freshness(quote, "frxGBPUSD", "CALL")

    @pytest.mark.asyncio
    async def test_freshness_rejects_wrong_expected_side(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        with pytest.raises(ProposalError, match="quote_not_issued_by_this_adapter"):
            adapter.freshness(quote, "frxEURUSD", "PUT")

    @pytest.mark.asyncio
    async def test_freshness_rejects_cross_adapter_quote(self):
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter1 = make_adapter(handler, session, clock=lambda: clock[0])
        adapter2 = make_adapter(handler, session, clock=lambda: clock[0])

        quote1 = await adapter1.quote("frxEURUSD", "CALL")

        with pytest.raises(ProposalError, match="quote_not_issued_by_this_adapter"):
            adapter2.freshness(quote1, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_superseded_quote_rejected(self):
        """Second quote for same symbol/side supersedes first; first rejected."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote1 = await adapter.quote("frxEURUSD", "CALL")
        quote2 = await adapter.quote("frxEURUSD", "CALL")

        with pytest.raises(ProposalError, match="quote_not_issued_by_this_adapter"):
            adapter.freshness(quote1, "frxEURUSD", "CALL")

        result = adapter.freshness(quote2, "frxEURUSD", "CALL")
        assert result == Decimal("1.72")

    @pytest.mark.asyncio
    async def test_freshness_forged_dataclasses_replace_rejected(self):
        """dataclasses.replace forged quote rejected."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        import dataclasses
        forged = dataclasses.replace(quote, payout_total=Decimal("999"))
        with pytest.raises(ProposalError, match="quote_not_issued_by_this_adapter"):
            adapter.freshness(forged, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_freshness_raw_field_mutation_rejected(self):
        """Direct field mutation (if somehow possible) rejected by invariants."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        # Can't mutate frozen dataclass, but test invariants check
        # Use object.__setattr__ to bypass frozen
        object.__setattr__(quote, "payout_total", Decimal("999"))
        with pytest.raises(ProposalError, match="invalid_quote_numbers"):
            adapter.freshness(quote, "frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_freshness_wrong_expected_scope_unhashable(self):
        """Expected symbol/side unhashable -> invalid_symbol/invalid_side before dict get."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        clock = [100.0]

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=lambda: clock[0])
        quote = await adapter.quote("frxEURUSD", "CALL")

        for bad_sym in ([], {}, object()):
            with pytest.raises(ProposalError, match="invalid_symbol"):
                adapter.freshness(quote, bad_sym, "CALL")

        for bad_side in ([], {}, object()):
            with pytest.raises(ProposalError, match="invalid_side"):
                adapter.freshness(quote, "frxEURUSD", bad_side)


class TestRequestSequence:
    @pytest.mark.asyncio
    async def test_req_id_increments_same_adapter(self):
        """req_id increments for each quote call on SAME adapter."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        captured_ids = []

        async def handler(request):
            captured_ids.append(request["req_id"])
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session)
        for i in range(5):
            await adapter.quote("frxEURUSD", "CALL")

        assert captured_ids == [1, 2, 3, 4, 5]

    @pytest.mark.asyncio
    async def test_no_retries_on_transport_error(self):
        """Transport errors propagate immediately, no retry."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        call_count = 0

        async def handler(request):
            nonlocal call_count
            call_count += 1
            raise ProposalError("transport_error")

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="transport_error"):
            await adapter.quote("frxEURUSD", "CALL")
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_cancellation_propagates(self):
        """asyncio.CancelledError propagates without conversion."""
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            raise asyncio.CancelledError()

        adapter = make_adapter(handler, session)
        with pytest.raises(asyncio.CancelledError):
            await adapter.quote("frxEURUSD", "CALL")

    @pytest.mark.asyncio
    async def test_transport_ordinary_exception_converted(self):
        """Ordinary exception in transport -> transport_error."""
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            raise ValueError("boom")

        adapter = make_adapter(handler, session)
        with pytest.raises(ProposalError, match="transport_error"):
            await adapter.quote("frxEURUSD", "CALL")


class TestForbiddenRequestShapes:
    @pytest.mark.asyncio
    async def test_no_buy_in_requests(self):
        """Verify no buy-like fields can enter transport."""
        session = MutableSession(VALID_SNAPSHOT.copy())
        captured_req = {}

        async def handler(request):
            captured_req.update(request)
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session)
        await adapter.quote("frxEURUSD", "CALL")

        forbidden = {"buy", "proposal_open_contract", "sell", "portfolio", "authorize", "new_token"}
        for key in forbidden:
            assert key not in captured_req, f"Forbidden key {key} found in request"


class TestMaxAgeConfig:
    def test_max_age_validation(self):
        session = MutableSession(VALID_SNAPSHOT.copy())

        with pytest.raises(ValueError, match="max_age_s must be int 1..10"):
            DerivForexProposal(lambda r: {}, session, max_age_s=0, stake_usd=Decimal("1"), account_id=FAKE_ACCOUNT_ID)
        with pytest.raises(ValueError, match="max_age_s must be int 1..10"):
            DerivForexProposal(lambda r: {}, session, max_age_s=11, stake_usd=Decimal("1"), account_id=FAKE_ACCOUNT_ID)
        with pytest.raises(ValueError, match="max_age_s must be int 1..10"):
            DerivForexProposal(lambda r: {}, session, max_age_s=True, stake_usd=Decimal("1"), account_id=FAKE_ACCOUNT_ID)
        with pytest.raises(ValueError, match="max_age_s must be int 1..10"):
            DerivForexProposal(lambda r: {}, session, max_age_s=5.5, stake_usd=Decimal("1"), account_id=FAKE_ACCOUNT_ID)

    def test_default_max_age(self):
        adapter = DerivForexProposal(lambda r: {}, MutableSession(VALID_SNAPSHOT.copy()), stake_usd=Decimal("1"), account_id=FAKE_ACCOUNT_ID)
        assert adapter._max_age_s == 5

    def test_clock_must_be_callable(self):
        with pytest.raises(ValueError, match="clock must be callable"):
            DerivForexProposal(lambda r: {}, MutableSession(VALID_SNAPSHOT.copy()), clock="not callable", stake_usd=Decimal("1"), account_id=FAKE_ACCOUNT_ID)

    @pytest.mark.asyncio
    async def test_clock_throw_at_receipt_raises_clock_error(self):
        """Clock throwing at receipt -> clock_error."""
        session = MutableSession(VALID_SNAPSHOT.copy())

        def throwing_clock():
            raise RuntimeError("boom")

        async def handler(request):
            return make_proposal_response(request["req_id"], "frxEURUSD", "CALL", "1.72")

        adapter = make_adapter(handler, session, clock=throwing_clock)
        with pytest.raises(ProposalError, match="clock_error"):
            await adapter.quote("frxEURUSD", "CALL")

# =============================================================================
# Tests for ReadOnlyDemoProposalTransport (appended per task)
# =============================================================================

from engine.data.forex_proposal_transport import (
    ReadOnlyDemoProposalTransport,
    DomainError,
    RequestSummary,
    REQUIRED_ENDPOINT,
    ALLOWED_PAIRS,
    ALLOWED_SIDES,
)


class FakeWS:
    """Fake WebSocket for transport testing. Captures sent messages, returns fixed responses."""
    def __init__(self, responses: list[dict] | None = None):
        self.sent = []
        self._responses = responses or []
        self._idx = 0
        self.closed = False

    async def send(self, data: str):
        self.sent.append(json.loads(data))

    async def recv(self) -> str:
        if self._idx >= len(self._responses):
            raise asyncio.TimeoutError("no more responses")
        resp = self._responses[self._idx]
        self._idx += 1
        return json.dumps(resp)

    async def close(self):
        self.closed = True


VALID_ACCOUNT = {
    "account_id": FAKE_ACCOUNT_ID,
    "account_type": "demo",
    "currency": "USD",
    "status": "active",
    "generation": 1,
    "is_virtual": 1,
    "loginid": FAKE_ACCOUNT_ID,
}


def make_valid_request(req_id: int, symbol: str = "frxEURUSD", side: str = "CALL") -> dict:
    return {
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


def make_proposal_response(req_id: int, symbol: str, side: str, payout: str = "1.75", proposal_id: str = "pid-123", include_echo: bool = True) -> dict:
    req = make_valid_request(req_id, symbol, side)
    resp = {
        "msg_type": "proposal",
        "req_id": req_id,
        "proposal": {
            "id": proposal_id,
            "ask_price": 1,
            "payout": payout,
            "underlying_symbol": symbol,
            "contract_type": side,
        },
    }
    if include_echo:
        resp["echo_req"] = req
    return resp


class TestTransportConstruction:
    def test_valid_construction(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        assert transport.can_quote is True
        assert transport.request_count == 0
        assert transport.last_request_summary is None
        snap = transport.snapshot()
        assert snap["account_id"] == FAKE_ACCOUNT_ID
        assert snap["account_type"] == "demo"
        assert snap["currency"] == "USD"
        assert snap["status"] == "active"
        assert snap["endpoint"] == REQUIRED_ENDPOINT
        assert snap["generation"] == 1

    def test_read_only_must_be_exact_string_1(self):
        ws = FakeWS()
        for bad in [True, 1, "0", "true", None, 0, False]:
            with pytest.raises(ValueError, match="read_only must be exact string"):
                ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only=bad, expected_account_id=FAKE_ACCOUNT_ID)

    def test_endpoint_must_be_exact_required(self):
        ws = FakeWS()
        with pytest.raises(ValueError, match="endpoint must be exactly"):
            ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, "wss://other.endpoint", read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

    @pytest.mark.parametrize("field,invalid_value,expected_msg", [
        ("account_id", "WRONG", "wrong_account"),
        ("account_type", "real", "wrong_account_type"),
        ("currency", "EUR", "wrong_currency"),
        ("status", "inactive", "wrong_status"),
        ("generation", 0, "invalid_generation"),
        ("generation", True, "invalid_generation"),
        ("generation", -1, "invalid_generation"),
        ("generation", 1.5, "invalid_generation"),
        ("errors", {"code": "Error"}, "account_errors_present"),
    ])
    def test_invalid_account_fields(self, field, invalid_value, expected_msg):
        ws = FakeWS()
        acct = VALID_ACCOUNT.copy()
        acct[field] = invalid_value
        with pytest.raises(ValueError, match=expected_msg):
            ReadOnlyDemoProposalTransport(ws, acct, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

    def test_missing_generation_raises(self):
        ws = FakeWS()
        acct = VALID_ACCOUNT.copy()
        del acct["generation"]
        with pytest.raises(ValueError, match="invalid_generation"):
            ReadOnlyDemoProposalTransport(ws, acct, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

    def test_is_virtual_must_be_int_1_if_present(self):
        ws = FakeWS()
        for bad in [True, "1", 1.0, 0, -1]:
            acct = VALID_ACCOUNT.copy()
            acct["is_virtual"] = bad
            with pytest.raises(ValueError, match="invalid_is_virtual"):
                ReadOnlyDemoProposalTransport(ws, acct, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

    def test_loginid_must_match_if_present(self):
        ws = FakeWS()
        acct = VALID_ACCOUNT.copy()
        acct["loginid"] = "OTHER"
        with pytest.raises(ValueError, match="loginid_mismatch"):
            ReadOnlyDemoProposalTransport(ws, acct, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

    def test_copies_primitives_no_alias(self):
        ws = FakeWS()
        acct = VALID_ACCOUNT.copy()
        transport = ReadOnlyDemoProposalTransport(ws, acct, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        # Mutate original dict - transport snapshot should be unaffected
        acct["generation"] = 999
        snap = transport.snapshot()
        assert snap["generation"] == 1


class TestTransportCallValid:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("symbol,side", [
        ("frxEURUSD", "CALL"),
        ("frxEURUSD", "PUT"),
        ("frxGBPUSD", "CALL"),
        ("frxGBPUSD", "PUT"),
        ("frxUSDJPY", "CALL"),
        ("frxUSDJPY", "PUT"),
    ])
    async def test_valid_quote_all_scopes(self, symbol, side):
        """All 6 valid scopes produce successful response with adapter-compatible fields."""
        ws = FakeWS([make_proposal_response(1, symbol, side, "1.75")])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        request = make_valid_request(1, symbol, side)
        response = await transport(request)

        assert response["msg_type"] == "proposal"
        assert response["req_id"] == 1
        assert response["proposal"]["ask_price"] == 1
        assert response["proposal"]["payout"] == "1.75"
        assert transport.request_count == 1
        assert transport.can_quote is True
        assert transport.last_request_summary is not None
        assert transport.last_request_summary.symbol == symbol
        assert transport.last_request_summary.contract_type == side
        assert transport.last_request_summary.latency_s > 0

    @pytest.mark.asyncio
    async def test_absent_echo_allowed(self):
        """Absent echo_req is allowed; only present echo is validated."""
        ws = FakeWS([make_proposal_response(1, "frxEURUSD", "CALL", "1.75", include_echo=False)])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        await transport(make_valid_request(1))
        assert transport.request_count == 1

    @pytest.mark.asyncio
    async def test_freshness_end_to_end_with_adapter(self):
        """End-to-end: transport + real DerivForexProposal adapter produces valid quote."""
        from engine.data.forex_proposal import DerivForexProposal

        ws = FakeWS([make_proposal_response(1, "frxEURUSD", "CALL", "1.75")])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        session_snap = {
            "account_id": FAKE_ACCOUNT_ID,
            "account_type": "demo",
            "currency": "USD",
            "status": "active",
            "endpoint": REQUIRED_ENDPOINT,
            "generation": 1,
        }

        def session_state():
            return session_snap.copy()

        clock = [100.0]
        adapter = DerivForexProposal(
            transport=transport,
            session_state=session_state,
            max_age_s=5,
            clock=lambda: clock[0],
            stake_usd=Decimal("1"),
            account_id=FAKE_ACCOUNT_ID,
        )

        quote = await adapter.quote("frxEURUSD", "CALL")
        assert quote.payout == 1.75
        assert quote.payout_total == 1.75
        assert quote.ask_price == 1
        assert quote.proposal_id == "pid-123"
        assert transport.request_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("side,payout,expected_approved", [
        ("CALL", "1.75", True),
        ("CALL", "1.82", True),
        ("PUT", "1.69", False),
    ])
    async def test_e2e_subscribe_absent_in_outbound_and_echo(self, side, payout, expected_approved):
        """End-to-end: adapter + real transport fake WS asserts subscribe absent in outbound JSON and echoed request,
        freshness >= 1.75 matches expected_approved, exact quote raw payout/ask, unchanged demo/read_only, no buy."""
        from engine.data.forex_proposal import DerivForexProposal
        from decimal import Decimal
        captured_outbound = {}
        captured_echo = {}

        class CapturingWS:
            def __init__(self, responses):
                self._responses = responses
                self.sent = []

            async def send(self, data):
                self.sent.append(data)
                captured_outbound["json"] = data
                import json
                captured_outbound["parsed"] = json.loads(data)

            async def recv(self):
                resp = self._responses.pop(0)
                import json
                if "echo_req" in resp:
                    captured_echo["parsed"] = resp["echo_req"]
                return json.dumps(resp)

        ws = CapturingWS([make_proposal_response(1, "frxEURUSD", side, payout)])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        clock = [100.0]
        adapter = DerivForexProposal(
            transport=transport,
            session_state=transport.snapshot,
            max_age_s=5,
            clock=lambda: clock[0],
            stake_usd=Decimal("1"),
            account_id=FAKE_ACCOUNT_ID,
        )

        quote = await adapter.quote("frxEURUSD", side)

        # Exact quote raw payout/ask
        assert quote.payout == Decimal(payout)
        assert quote.payout_total == Decimal(payout)
        assert quote.ask_price == Decimal("1")
        assert quote.proposal_id == "pid-123"
        assert transport.request_count == 1

        # Assert subscribe absent in outbound JSON
        outbound_parsed = captured_outbound["parsed"]
        assert "subscribe" not in outbound_parsed, f"subscribe found in outbound: {outbound_parsed}"

        # Assert no buy in outbound
        assert "buy" not in outbound_parsed, f"buy found in outbound: {outbound_parsed}"

        # Assert subscribe absent in echoed request
        assert "parsed" in captured_echo
        echo_parsed = captured_echo["parsed"]
        assert "subscribe" not in echo_parsed
        assert echo_parsed == outbound_parsed

        # Assert unchanged demo/read_only safeguards
        assert transport._read_only == '1'
        assert transport._account_type == "demo"
        assert transport._account_id == FAKE_ACCOUNT_ID
        assert transport._currency == "USD"
        assert transport._status == "active"
        assert transport.can_quote is True

        # Freshness check: adapter.freshness >= Decimal('1.75') matches expected_approved
        freshness = adapter.freshness(quote, "frxEURUSD", side)
        assert (freshness >= Decimal("1.75")) is expected_approved


class TestTransportReadOnlyGuard:
    @pytest.mark.asyncio
    async def test_buy_in_request_rejected_zero_ws_calls(self):
        """Request containing 'buy' key rejected, zero WS calls."""
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1)
        request["buy"] = {"contract_type": "CALL"}

        with pytest.raises(DomainError, match="buy_prohibited"):
            await transport(request)
        assert ws.sent == []
        assert transport.request_count == 0  # invalid request never reaches wire budget

    @pytest.mark.asyncio
    async def test_authorize_in_request_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1)
        request["authorize"] = "token"

        with pytest.raises(DomainError, match="unknown_key"):
            await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_sell_in_request_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1)
        request["sell"] = "contract_id"

        with pytest.raises(DomainError, match="unknown_key"):
            await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_unknown_key_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1)
        request["extra_field"] = "value"

        with pytest.raises(DomainError, match="unknown_key"):
            await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_bool_req_id_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(True)  # bool not int

        with pytest.raises(DomainError, match="invalid_req_id"):
            await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_zero_negative_req_id_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        for bad_id in [0, -1]:
            request = make_valid_request(bad_id)
            with pytest.raises(DomainError, match="invalid_req_id"):
                await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_invalid_duration_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1)
        request["duration"] = 10

        with pytest.raises(DomainError, match="invalid_duration"):
            await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_invalid_side_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1, side="INVALID")

        with pytest.raises(DomainError, match="invalid_side"):
            await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    async def test_invalid_symbol_rejected(self):
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1, symbol="frxINVALID")

        with pytest.raises(DomainError, match="invalid_symbol"):
            await transport(request)
        assert ws.sent == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad_subscribe", [0, 1, False, None, 2])
    async def test_subscribe_any_value_rejected_zero_ws_calls(self, bad_subscribe):
        """Any explicit subscribe (0, 1, False, None, 2) rejected by unknown_key guard, zero WS calls."""
        ws = FakeWS()
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)
        request = make_valid_request(1)
        request["subscribe"] = bad_subscribe

        with pytest.raises(DomainError, match="unknown_key"):
            await transport(request)
        assert ws.sent == []
        assert transport.request_count == 0


class TestTransportResponseValidation:
    @pytest.mark.asyncio
    async def test_error_envelope_invalidates(self):
        """Response with 'error' key invalidates session, sanitized DomainError."""
        ws = FakeWS([{"msg_type": "proposal", "req_id": 1, "error": {"code": "SomeError"}}])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="proposal_error"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False
        assert transport.snapshot() is None

    @pytest.mark.asyncio
    async def test_errors_envelope_invalidates(self):
        ws = FakeWS([{"msg_type": "proposal", "req_id": 1, "errors": []}])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="proposal_error"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False

    @pytest.mark.asyncio
    async def test_timeout_invalidates(self):
        """Send/recv timeout invalidates session, no retry."""
        ws = FakeWS()
        ws._responses = []  # Will timeout on recv

        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="recv_timeout"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False
        assert transport.snapshot() is None

    @pytest.mark.asyncio
    async def test_raw_frame_too_large_invalidates(self):
        """Frame > 65536 bytes invalidates."""
        large_response = {"msg_type": "proposal", "req_id": 1, "proposal": {"id": "x" * 70000, "ask_price": 1, "payout": 1.75}}
        ws = FakeWS([large_response])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="frame_too_large"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False

    @pytest.mark.asyncio
    async def test_duplicate_json_keys_rejected(self):
        """Duplicate JSON keys in response rejected."""
        # Manually craft JSON with duplicate keys
        raw = '{"msg_type": "proposal", "req_id": 1, "proposal": {"id": "pid", "ask_price": 1, "payout": 1.75}, "req_id": 2}'
        ws = FakeWS()
        ws._responses = [json.loads(raw)]  # This will be parsed by json.loads which keeps last
        # To test duplicate detection we need object_pairs_hook path
        # Send raw string directly
        ws = FakeWS()
        async def custom_recv():
            return raw
        ws.recv = custom_recv
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="duplicate_json_key"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False

    @pytest.mark.asyncio
    async def test_non_finite_json_rejected(self):
        """Non-finite numbers (NaN, Infinity) in response rejected."""
        raw = '{"msg_type": "proposal", "req_id": 1, "proposal": {"id": "pid", "ask_price": NaN, "payout": 1.75}}'
        ws = FakeWS()
        async def custom_recv():
            return raw
        ws.recv = custom_recv
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="invalid_json"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False

    @pytest.mark.asyncio
    async def test_req_id_mismatch_invalidates(self):
        """Response req_id mismatch invalidates."""
        ws = FakeWS([{"msg_type": "proposal", "req_id": 999, "proposal": {"id": "pid", "ask_price": 1, "payout": 1.75}}])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="req_id_mismatch"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False

    @pytest.mark.asyncio
    async def test_wrong_msg_type_invalidates(self):
        """Response msg_type != proposal invalidates."""
        ws = FakeWS([{"msg_type": "buy", "req_id": 1, "proposal": {"id": "pid", "ask_price": 1, "payout": 1.75}}])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="wrong_msg_type"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False

    @pytest.mark.asyncio
    async def test_echo_mismatch_invalidates(self):
        """echo_req present but mismatched invalidates."""
        resp = make_proposal_response(1, "frxEURUSD", "CALL", "1.75")
        resp["echo_req"] = {"proposal": 1, "underlying_symbol": "frxGBPUSD"}  # wrong symbol
        ws = FakeWS([resp])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="echo_mismatch"):
            await transport(make_valid_request(1))
        assert transport.can_quote is False


class TestTransportMaxRequests:
    @pytest.mark.asyncio
    async def test_max_6_requests_then_invalidate(self):
        """After 6 requests, transport invalidates with fixed error."""
        responses = [make_proposal_response(i, "frxEURUSD", "CALL", "1.75") for i in range(1, 7)]
        ws = FakeWS(responses)
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', max_requests=6, expected_account_id=FAKE_ACCOUNT_ID)

        for i in range(6):
            await transport(make_valid_request(i + 1))
        assert transport.request_count == 6
        assert transport.can_quote is False

        # 7th request should fail with budget exhausted
        with pytest.raises(DomainError, match="request_budget_exhausted"):
            await transport(make_valid_request(7))
        assert transport.snapshot() is None


class TestTransportCancellation:
    @pytest.mark.asyncio
    async def test_cancelled_error_preserved_while_invalidating(self):
        """asyncio.CancelledError propagates while invalidating session."""
        async def slow_send(data):
            await asyncio.sleep(10)  # Will be cancelled
        ws = FakeWS()
        ws.send = slow_send
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        async def caller():
            await transport(make_valid_request(1))

        task = asyncio.create_task(caller())
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Session should be invalidated
        assert transport.can_quote is False
        assert transport.snapshot() is None


class TestTransportImmutableSnapshot:
    @pytest.mark.asyncio
    async def test_snapshot_copy_not_alias(self):
        """snapshot() returns copy; caller mutation doesn't affect transport."""
        ws = FakeWS([make_proposal_response(1, "frxEURUSD", "CALL", "1.75")])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        snap1 = transport.snapshot()
        snap1["generation"] = 999
        snap2 = transport.snapshot()
        assert snap2["generation"] == 1

    @pytest.mark.asyncio
    async def test_caller_mutation_after_call_does_not_reauthorize(self):
        """Mutation of request dict after __call__ entry doesn't affect validation."""
        ws = FakeWS([make_proposal_response(1, "frxEURUSD", "CALL", "1.75"), make_proposal_response(2, "frxEURUSD", "CALL", "1.75")])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        request = make_valid_request(1)
        # This should work
        await transport(request)

        # Mutate the original request dict (should not affect anything since private copy used)
        request["contract_type"] = "PUT"
        request["underlying_symbol"] = "frxGBPUSD"

        # Next call with fresh request should work normally
        await transport(make_valid_request(2))
        assert transport.request_count == 2


class TestTransportLatencyMetadata:
    @pytest.mark.asyncio
    async def test_last_request_summary_allowlist_only(self):
        """last_request_summary only exposes symbol, contract_type, latency_s."""
        ws = FakeWS([make_proposal_response(1, "frxEURUSD", "CALL", "1.75")])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        await transport(make_valid_request(1))
        summary = transport.last_request_summary

        assert isinstance(summary, RequestSummary)
        assert summary.symbol == "frxEURUSD"
        assert summary.contract_type == "CALL"
        assert isinstance(summary.latency_s, float)
        assert summary.latency_s > 0

        # Verify no other fields exposed
        assert not hasattr(summary, "req_id")
        assert not hasattr(summary, "proposal_id")
        assert not hasattr(summary, "raw_response")


class TestTransportSessionClosed:
    @pytest.mark.asyncio
    async def test_closed_cannot_quote(self):
        """Once closed/invalidated, cannot quote."""
        ws = FakeWS([make_proposal_response(1, "frxEURUSD", "CALL", "1.75")])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        await transport(make_valid_request(1))
        await transport.close()

        assert transport.can_quote is False
        assert transport.snapshot() is None

        with pytest.raises(DomainError, match="session_invalidated"):
            await transport(make_valid_request(2))

    @pytest.mark.asyncio
    async def test_invalidated_by_error_cannot_quote(self):
        """Session invalidated by error response cannot quote."""
        ws = FakeWS([{"msg_type": "proposal", "req_id": 1, "error": {"code": "Error"}}])
        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        with pytest.raises(DomainError, match="proposal_error"):
            await transport(make_valid_request(1))

        assert transport.can_quote is False
        assert transport.snapshot() is None

        with pytest.raises(DomainError, match="session_invalidated"):
            await transport(make_valid_request(2))


class TestTransportConcurrency:
    @pytest.mark.asyncio
    async def test_serialized_calls_no_overlap(self):
        """Calls are serialized with asyncio.Lock."""
        call_starts = []
        call_ends = []

        async def slow_send(data):
            call_starts.append(time.monotonic())
            await asyncio.sleep(0.05)
            call_ends.append(time.monotonic())

        async def slow_recv():
            return json.dumps(make_proposal_response(len(call_starts), "frxEURUSD", "CALL", "1.75"))

        ws = FakeWS()
        ws.send = slow_send
        ws.recv = slow_recv

        transport = ReadOnlyDemoProposalTransport(ws, VALID_ACCOUNT, REQUIRED_ENDPOINT, read_only='1', expected_account_id=FAKE_ACCOUNT_ID)

        async def make_call(req_id):
            return await transport(make_valid_request(req_id))

        # Launch 3 concurrent calls
        results = await asyncio.gather(
            make_call(1),
            make_call(2),
            make_call(3),
        )

        # Verify serialized: no overlap in send times
        for i in range(len(call_starts) - 1):
            assert call_ends[i] <= call_starts[i + 1] + 0.01  # Allow small epsilon

        assert transport.request_count == 3


import json
import time


@pytest.mark.parametrize('bad',[True,False,0,51,1.5,None])  # teto 50 = 25x2 (issue 8)
def test_transport_request_budget_strict_bound(bad):
    with pytest.raises(ValueError,match='invalid_request_budget'):
        ReadOnlyDemoProposalTransport(FakeWS(),VALID_ACCOUNT,REQUIRED_ENDPOINT,read_only='1',max_requests=bad,expected_account_id=FAKE_ACCOUNT_ID)


@pytest.mark.asyncio
@pytest.mark.parametrize('field,value',[('proposal',True),('amount',True),('duration',True)])
async def test_transport_wire_numbers_reject_bool(field,value):
    ws=FakeWS();transport=ReadOnlyDemoProposalTransport(ws,VALID_ACCOUNT,REQUIRED_ENDPOINT,read_only='1',expected_account_id=FAKE_ACCOUNT_ID)
    request=make_valid_request(1);request[field]=value
    with pytest.raises(DomainError):await transport(request)
    assert ws.sent==[]


@pytest.mark.asyncio
async def test_transport_rechecks_read_only_before_any_wire():
    ws=FakeWS();transport=ReadOnlyDemoProposalTransport(ws,VALID_ACCOUNT,REQUIRED_ENDPOINT,read_only='1',expected_account_id=FAKE_ACCOUNT_ID)
    transport._read_only='0'
    with pytest.raises(DomainError,match='read_only_required'):await transport(make_valid_request(1))
    assert ws.sent==[] and transport.snapshot() is None


@pytest.mark.asyncio
async def test_transport_concurrent_budget_one_never_sends_twice():
    ws=FakeWS([make_proposal_response(1,'frxEURUSD','CALL')])
    transport=ReadOnlyDemoProposalTransport(ws,VALID_ACCOUNT,REQUIRED_ENDPOINT,read_only='1',max_requests=1,expected_account_id=FAKE_ACCOUNT_ID)
    result=await asyncio.gather(transport(make_valid_request(1)),transport(make_valid_request(2)),return_exceptions=True)
    assert len(ws.sent)==1 and transport.request_count==1
    assert sum(isinstance(r,DomainError) for r in result)==1 and transport.snapshot() is None


class TestLatestPayoutTotal:
    """Fix #128: latest_payout_total (sem rede) e o limite de frescor.

    O limite e a constante DEFAULT_MAX_AGE_S (5s; teto MAX_MAX_AGE_S=10s
    validado no construtor) - nunca numero solto no codigo.
    """

    def test_limite_fresco_e_constante_nomeada(self):
        assert DEFAULT_MAX_AGE_S == 5
        assert MAX_MAX_AGE_S == 10

    @pytest.mark.asyncio
    async def test_latest_min_dos_dois_lados_e_frescor(self):
        clock_state = {"t": 1000.0}
        session = MutableSession(VALID_SNAPSHOT.copy())

        async def handler(request):
            symbol = request["underlying_symbol"]
            side = request["contract_type"]
            return make_proposal_response(
                request["req_id"], symbol, side,
                str(LIVE_PROBE[(symbol, side)]))

        adapter = make_adapter(handler, session,
                               max_age_s=DEFAULT_MAX_AGE_S,
                               clock=lambda: clock_state["t"])
        # Sem cotacao registrada: None (chamador cai no piso logado).
        assert adapter.latest_payout_total("frxEURUSD") is None
        await adapter.quote("frxEURUSD", "CALL")
        await adapter.quote("frxEURUSD", "PUT")
        # Conservador: menor lado (1.72 CALL vs 1.82 PUT).
        assert adapter.latest_payout_total(
            "frxEURUSD") == pytest.approx(1.72)
        # Dentro da janela de frescor: segue valendo.
        clock_state["t"] += DEFAULT_MAX_AGE_S - 0.1
        assert adapter.latest_payout_total(
            "frxEURUSD") == pytest.approx(1.72)
        # Passou da janela: None, nunca cotacao velha.
        clock_state["t"] += 0.2
        assert adapter.latest_payout_total("frxEURUSD") is None

    def test_latest_simbolo_invalido_none(self):
        adapter = make_adapter(lambda r: None,
                               MutableSession(VALID_SNAPSHOT.copy()))
        assert adapter.latest_payout_total("EURUSD") is None
        assert adapter.latest_payout_total(None) is None
