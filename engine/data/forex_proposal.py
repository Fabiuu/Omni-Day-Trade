"""Forex proposal adapter for Deriv demo. Proposal-only, no buy, no auth secrets.

session_state is a TRUSTED caller-supplied REST-verified session snapshot.
This adapter does NOT authenticate REST or establish is_virtual/loginid.
"""
from __future__ import annotations

import asyncio
import math
import re
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Callable, Awaitable
from engine.data.stake_json import stake_json
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

# issue 8: os 25 pares do recibo publico; fora = invalid_symbol.
ALLOWED_PAIRS = FOREX_UNIVERSE_20261112
ALLOWED_SIDES = frozenset({"CALL", "PUT"})
REQUIRED_ACCOUNT_TYPE = "demo"
REQUIRED_CURRENCY = "USD"
REQUIRED_STATUS = "active"
REQUIRED_ENDPOINT = "wss://api.derivws.com/trading/v1/options/ws/demo"
STAKE = Decimal("1")
DURATION_S = 900
DEFAULT_MAX_AGE_S = 5
MAX_MAX_AGE_S = 10
MAX_REGISTRY_SIZE = 50  # 25 pares x 2 lados (issue 8)
PROPOSAL_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,128}$')


class ProposalError(Exception):
    """Domain error for proposal failures. Fixed strings, no raw payload."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, repr=False)
class Quote:
    """Immutable proposal quote. Identity-bound to issuing adapter instance."""
    account_id: str
    symbol: str
    side: str
    stake: Decimal
    currency: str
    duration_s: int
    proposal_id: str
    ask_price: Decimal
    payout: Decimal
    payout_total: Decimal
    received_mono: float
    generation: int
    source: str
    payout_is_live: bool


class DerivForexProposal:
    """Proposal-only adapter for Deriv forex demo.

    Injected transport and session_state callables; no raw transport exposed.
    Single injected monotonic clock for receipt and freshness.
    Maintains bounded registry of issued quotes for identity verification.
    The expected demo account id is injected (derived at runtime by the
    caller from the Deriv token); never a fixed literal in code.
    """

    def __init__(
        self,
        transport: Callable[[dict], Awaitable[dict]],
        session_state: Callable[[], dict | None],
        max_age_s: int = DEFAULT_MAX_AGE_S,
        clock: Callable[[], float] = time.monotonic,
        *,
        stake_usd: Decimal,
        account_id: str,
    ) -> None:
        if type(max_age_s) is not int or max_age_s <= 0 or max_age_s > MAX_MAX_AGE_S:
            raise ValueError("max_age_s must be int 1..10")
        if not callable(clock):
            raise ValueError("clock must be callable")
        if type(stake_usd) is not Decimal or not stake_usd.is_finite() or stake_usd <= 0:
            raise ValueError("stake_usd must be positive finite Decimal")
        if stake_usd != stake_usd.quantize(Decimal("0.01")):
            raise ValueError("stake_usd must have at most 2 decimals")
        if (type(account_id) is not str or not account_id
                or re.fullmatch(r'[A-Za-z0-9_-]{1,128}', account_id) is None):
            raise ValueError("account_id must be a valid demo account id")
        self._transport = transport
        self._session_state = session_state
        self._max_age_s = max_age_s
        self._clock = clock
        self._stake_usd = stake_usd
        self._account_id = account_id
        self._req_id = 0
        # Bounded registry of issued quotes keyed by (symbol, side)
        self._issued: dict[tuple[str, str], Quote] = {}

    @property
    def stake_usd(self) -> Decimal:
        return self._stake_usd

    def _snapshot(self) -> dict:
        """Call session_state, catch ordinary exceptions, return validated snapshot copy."""
        try:
            snap = self._session_state()
        except Exception:
            raise ProposalError("session_error") from None
        return self._validate_session(snap, "snapshot")

    def _now(self) -> float:
        """Call clock, catch ordinary exceptions, return validated finite positive float."""
        try:
            now = self._clock()
        except Exception:
            raise ProposalError("clock_error") from None
        if type(now) not in (int, float) or not math.isfinite(now) or now <= 0:
            raise ProposalError("clock_error")
        return now

    def _validate_session(self, snap: dict | None, context: str) -> dict:
        """Validate session snapshot matches exact required demo account.
        Returns copy of critical primitives to prevent aliasing mutations.
        """
        if snap is None:
            raise ProposalError("no_session")
        if not isinstance(snap, dict):
            raise ProposalError("invalid_session_snapshot")

        # Extract and validate critical fields
        account_id = snap.get("account_id")
        account_type = snap.get("account_type")
        currency = snap.get("currency")
        status = snap.get("status")
        endpoint = snap.get("endpoint")
        generation = snap.get("generation")

        if account_id != self._account_id:
            raise ProposalError("wrong_account")
        if account_type != REQUIRED_ACCOUNT_TYPE:
            raise ProposalError("wrong_account_type")
        if currency != REQUIRED_CURRENCY:
            raise ProposalError("wrong_currency")
        if status != REQUIRED_STATUS:
            raise ProposalError("wrong_status")
        if endpoint != REQUIRED_ENDPOINT:
            raise ProposalError("wrong_endpoint")
        if type(generation) is not int or generation <= 0:
            raise ProposalError("invalid_generation")

        # Return new dict with only validated primitives to prevent aliasing
        return {
            "account_id": account_id,
            "account_type": account_type,
            "currency": currency,
            "status": status,
            "endpoint": endpoint,
            "generation": generation,
        }

    def _build_request(self, symbol: str, side: str) -> dict:
        """Build proposal request. Callers cannot inject buy or other fields."""
        self._req_id += 1
        req_id = self._req_id
        return {
            "proposal": 1,
            "amount": stake_json(self._stake_usd),
            "basis": "stake",
            "contract_type": side,
            "currency": "USD",
            "duration": 15,
            "duration_unit": "m",
            "underlying_symbol": symbol,
            "req_id": req_id,
        }

    def _validate_numeric(self, value, field: str) -> Decimal:
        """Validate numeric value: must be str/int/float/Decimal, not bool; finite."""
        if isinstance(value, bool):
            raise ProposalError(f"invalid_{field}")
        if type(value) not in (str, int, float, Decimal):
            raise ProposalError(f"invalid_{field}")
        try:
            dec = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError):
            raise ProposalError(f"invalid_{field}")
        if not dec.is_finite():
            raise ProposalError(f"invalid_{field}")
        return dec

    def _validate_response(self, expected_request: dict, response: dict) -> dict:
        """Validate full response object. Raise ProposalError with fixed codes."""
        if not isinstance(response, dict):
            raise ProposalError("invalid_response_shape")

        # No error envelope - reject both 'error' and 'errors' keys presence
        if "error" in response or "errors" in response:
            raise ProposalError("proposal_error")

        # req_id exact match, non-bool int
        resp_req_id = response.get("req_id")
        if type(resp_req_id) is not int or resp_req_id != expected_request["req_id"]:
            raise ProposalError("req_id_mismatch")

        # msg_type must be proposal
        if response.get("msg_type") != "proposal":
            raise ProposalError("wrong_msg_type")

        proposal = response.get("proposal")
        if not isinstance(proposal, dict):
            raise ProposalError("missing_proposal")

        # proposal.id deterministic str bounded, safe printable
        pid = proposal.get("id")
        if type(pid) is not str or not pid or not PROPOSAL_ID_RE.fullmatch(pid):
            raise ProposalError("invalid_proposal_id")

        # ask_price must be exactly 1 (positive finite)
        ask = proposal.get("ask_price")
        if ask is None:
            raise ProposalError("missing_ask_price")
        ask_dec = self._validate_numeric(ask, "ask_price")
        if ask_dec <= 0 or ask_dec != self._stake_usd:
            raise ProposalError("invalid_ask_price")

        # payout positive finite <= 100
        payout = proposal.get("payout")
        if payout is None:
            raise ProposalError("missing_payout")
        payout_dec = self._validate_numeric(payout, "payout")
        if payout_dec <= 0 or payout_dec > Decimal("100"):
            raise ProposalError("invalid_payout")

        # echo_req if present must exactly equal expected_request (full dict equality)
        # Absent echo_req is allowed; present (including None) must match exactly
        if "echo_req" in response:
            if response["echo_req"] != expected_request:
                raise ProposalError("echo_mismatch")

        return proposal

    async def quote(self, symbol: str, side: str) -> Quote:
        """Get a single proposal quote for symbol and side.

        Validates pre/post session snapshot unchanged including generation.
        Returns immutable Quote registered to this adapter instance.
        """
        # Validate symbol and side BEFORE any transport call - fail closed on unhashable
        if type(symbol) is not str or symbol not in ALLOWED_PAIRS:
            raise ProposalError("invalid_symbol")
        if type(side) is not str or side not in ALLOWED_SIDES:
            raise ProposalError("invalid_side")

        # Pre-await session snapshot (copy of critical primitives)
        pre_snap = self._snapshot()

        # Build request and keep private copy for validation
        expected_request = self._build_request(symbol, side)
        # Pass copy to transport so transport mutation cannot affect validation
        outbound_request = expected_request.copy()

        # Call transport with timeout
        try:
            response = await asyncio.wait_for(self._transport(outbound_request), timeout=10.0)
        except asyncio.TimeoutError:
            raise ProposalError("timeout")
        except asyncio.CancelledError:
            raise
        except Exception:
            raise ProposalError("transport_error") from None

        # Verify request was not mutated by transport
        if outbound_request != expected_request:
            raise ProposalError("request_mutated")

        # Capture receipt immediately after response returns
        received_mono = self._now()

        # Post-await session snapshot - MUST be unchanged (even on error response)
        post_snap = self._snapshot()

        # Verify generation unchanged
        if pre_snap.get("generation") != post_snap.get("generation"):
            raise ProposalError("session_generation_changed")

        # Verify all critical fields unchanged
        for key in ("account_id", "account_type", "currency", "status", "endpoint"):
            if pre_snap.get(key) != post_snap.get(key):
                raise ProposalError("session_changed")

        # Validate response against expected_request
        proposal = self._validate_response(expected_request, response)

        # Verify req_id matches expected (frame correlation even if echo absent)
        if type(response.get("req_id")) is not int or response["req_id"] != expected_request["req_id"]:
            raise ProposalError("req_id_mismatch")

        # Compute payout_total = payout / ask_price (ask_price validated as exactly 1)
        pid = proposal["id"]
        ask_dec = self._validate_numeric(proposal["ask_price"], "ask_price")
        payout_dec = self._validate_numeric(proposal["payout"], "payout")
        payout_total = payout_dec / ask_dec

        generation = post_snap["generation"]

        quote = Quote(
            account_id=self._account_id,
            symbol=symbol,
            side=side,
            stake=self._stake_usd,
            currency=REQUIRED_CURRENCY,
            duration_s=DURATION_S,
            proposal_id=pid,
            ask_price=ask_dec,
            payout=payout_dec,
            payout_total=payout_total,
            received_mono=received_mono,
            generation=generation,
            source="deriv_proposal",
            payout_is_live=True,
        )

        # Register quote in bounded registry (max 50 keys: 25 pairs x 2 sides)
        key = (symbol, side)
        if len(self._issued) >= MAX_REGISTRY_SIZE and key not in self._issued:
            raise ProposalError("registry_full")
        self._issued[key] = quote

        return quote

    def latest_payout_total(self, symbol: str) -> float | None:
        """Menor payout_total FRESCO ja registrado para o par (os dois
        lados), lido do registro de cotacoes emitidas - NENHUMA chamada
        de rede (fix #128). None = sem cotacao fresca; o chamador cai
        no piso logado. Revalida a sessao como freshness(); nunca
        levanta. Conservador: o menor lado e o payout que limita o
        break-even dos dois lados."""
        try:
            if type(symbol) is not str or symbol not in ALLOWED_PAIRS:
                return None
            melhor = None
            for side in ALLOWED_SIDES:
                quote = self._issued.get((symbol, side))
                if quote is None:
                    continue
                try:
                    total = float(self.freshness(quote, symbol, side))
                except ProposalError:
                    continue
                if melhor is None or total < melhor:
                    melhor = total
            return melhor
        except Exception:
            return None

    def freshness(self, quote: Quote, expected_symbol: str, expected_side: str) -> Decimal:
        """Validate quote freshness against own clock.

        Requires exact quote identity currently issued by THIS adapter
        plus expected symbol and side supplied by caller.
        Returns payout_total if fresh, raises ProposalError if stale/future/invalid.
        Revalidates current session snapshot unchanged.
        """
        if not isinstance(quote, Quote):
            raise ProposalError("invalid_quote")

        # Validate expected_symbol/side types before dict get - no unhashable TypeError
        if type(expected_symbol) is not str or expected_symbol not in ALLOWED_PAIRS:
            raise ProposalError("invalid_symbol")
        if type(expected_side) is not str or expected_side not in ALLOWED_SIDES:
            raise ProposalError("invalid_side")

        # Verify quote was issued by THIS adapter and matches expected scope
        key = (expected_symbol, expected_side)
        issued = self._issued.get(key)
        if issued is not quote:
            raise ProposalError("quote_not_issued_by_this_adapter")

        now = self._now()
        age = now - quote.received_mono
        if age < 0 or age > self._max_age_s:
            raise ProposalError("stale_quote")

        # Revalidate current session snapshot unchanged
        curr_snap = self._snapshot()
        if curr_snap.get("generation") != quote.generation:
            raise ProposalError("session_generation_changed")
        if curr_snap.get("account_id") != quote.account_id:
            raise ProposalError("session_changed")

        # Validate quote fields still consistent with constants and expected scope
        if (quote.account_id != self._account_id or
            quote.symbol != expected_symbol or
            quote.side != expected_side or
            quote.stake != self._stake_usd or
            quote.currency != REQUIRED_CURRENCY or
            quote.duration_s != DURATION_S or
            quote.source != "deriv_proposal" or
            quote.payout_is_live is not True):
            raise ProposalError("invalid_quote_fields")

        # Validate raw numeric fields
        if (quote.ask_price is None or not quote.ask_price.is_finite() or
            quote.ask_price != self._stake_usd or
            quote.payout is None or not quote.payout.is_finite() or
            quote.payout <= 0 or quote.payout > Decimal("100") or
            quote.payout_total is None or not quote.payout_total.is_finite() or
            quote.payout_total <= 0 or quote.payout_total > Decimal("100")):
            raise ProposalError("invalid_quote_numbers")

        # Verify ratio consistency: payout_total == payout / ask_price
        expected_total = quote.payout / quote.ask_price
        if quote.payout_total != expected_total:
            raise ProposalError("invalid_quote_numbers")

        return quote.payout_total


def check_adapter_stake(adapter, forex_stake_usd):
    """Fail-closed: the session-frozen stake must be given and equal to the adapter stake."""
    if forex_stake_usd is None:
        raise ValueError("forex_stake_required")
    if type(forex_stake_usd) is not Decimal:
        raise ValueError("forex_stake_invalid")
    if forex_stake_usd != adapter.stake_usd:
        raise ValueError("stake_mismatch_adapter")
