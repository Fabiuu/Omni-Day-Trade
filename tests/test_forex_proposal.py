"""Tests for DerivForexProposal adapter. Offline only, injected fake transport/session."""
import asyncio
import math
from decimal import Decimal
import pytest

from engine.data.forex_proposal import (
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
