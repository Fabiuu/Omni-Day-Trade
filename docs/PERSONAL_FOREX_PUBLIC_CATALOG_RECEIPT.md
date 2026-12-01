# Public catalog receipt, offline stage A

Status: pure parser and receipt-age evidence, OFFLINE_TEST_BYTES only. No socket,
transport, CLI, file reading, configuration, account, live source, 24/7 session or
Windows acceptance. Readiness remains BLOCKED. Session V1 is unchanged.

## Input boundary

parse_catalog_receipt accepts exact bytes and keyword-only caller clock facts:
clock_epoch (32 lowercase hex), received_us/checked_us (exact integer0..2**53,
checked>=received), receipt_utc_ms (exact integer1..2**53). Booleans and subclasses
are rejected. UTC is presentation evidence, not admission time. Local integers
remain authoritative for receipt age; division to seconds occurs only for the
existing manifest's clock fields, never TTL admission. No clock is read implicitly.

Bytes1..262144, strict UTF8, duplicate keys/NaN/Infinity/unpaired surrogates/large
integers rejected. A string/escape-aware nesting scan precedes JSON decode;
container nesting<=8 and total decoded nodes (including keys)<=20000. No unpickle,
exec or unbounded recursive descent before this byte/depth cap. These are local
limits, not a provider response-size guarantee.

Success envelope has exactly active_symbols, echo_req, msg_type and req_id.
msg_type='active_symbols', req_id exact integer1. echo_req is exactly
{"active_symbols":"full","req_id":1}. full is chosen because the primary request
schema describes brief as a subset. No contract filter, passthrough, auth or
subscription. Extra/error/legacy/mixed/cross-request fields fail closed.
Top-level exactness is a local profile, not the entire provider schema.

The pure existing forex_universe_contract parser validates forex rows. Non-forex
rows are classified ONLY by market:string and counted filtered_nonforex. They
are NOT validated against all ten fields of official S8. Even a non-forex object
with only market is filtered by design. Do not claim integral S8 validation.
Malformed forex closes the whole manifest. Empty/no-forex input is CATALOG_EMPTY,
never a fallback asset or an operational empty account. No partial manifest is
returned on error. Open/suspended flags are retained, not eligibility approval.

Local forex profile is stricter than the official schema: subgroup=none,
major_pairs/minor_pairs submarkets, known currencies, AAA/BBB/frxAAABBB matching,
pip_size exactly float>0. Official schema only specifies strings/number there.
Unsupported profile is CATALOG_PROFILE_UNSUPPORTED, without normalization or
weakening the old parser. New valid provider values need a separate review.

## Immutable receipt and chained age evaluation

Result CatalogEvaluation contains immutable CatalogReceipt, checked_us and
WITHIN_LOCAL_RECEIPT_WINDOW or CATALOG_STALE. The receipt retains the frozen
manifest, exact integer receipt clocks/epoch and SHA256 of original bytes. No
raw envelope or mutable caller object is retained. Stale manifest is historical;
usable_pairs is empty when stale. Within-window pairs are informational, never
tradable instruments verified for a personal account.

TTL is a LOCAL informational policy60_000_000us inclusive, not a Deriv SLA or
source-generation freshness proof. This is not the directional adapter's30s TTL.
recheck_catalog_receipt takes the PREVIOUS evaluation, same epoch and new
checked_us. It rejects a checked_us smaller than the previous evaluation's
checked_us, not merely smaller than receipt time. The returned evaluation is the
next link. Example: received0 -> checked60_000_001 STALE -> checked1 is rejected,
not restored to WITHIN_WINDOW. Equal checked is idempotent. Recheck never changes
received, epoch, UTC, manifest or digest, and cannot renew expiry after UTC jumps.

Caller must keep and pass the newest evaluation. Clocks/epoch and object
construction are caller facts, not authentication or antitamper. Python frozen
dataclasses are not a hostile-caller security boundary. Reusing an old evaluation,
forging dataclass state or pretending fixture bytes arrived over a real socket
cannot be prevented by a pure library. No persistence/global high-water or
cross-process replay guarantee. Restart newepoch rejects the old receipt.

Public parse/recheck have no provenance/source setter. All supported construction
emits OFFLINE_TEST_BYTES. PUBLIC_SOCKET_RECEIPT is not emitted or accepted through
an API parameter. source_ttl_verified/account_eligibility_verified/
contract_900s_verified/execution_allowed/purchase_gate/live_ready/
windows_validated/calibrated are false. ExposureUNKNOWN; price/votes/settlement
UNAVAILABLE; WAITING_FOR_VERIFIED_INPUT. No intent/final/rollover/BUY or source
freshness is produced by age0 or elapsed900/1800s.

Errors expose only fixed CATALOG_* codes, never payload/echo/paths/exceptions.
CatalogReceiptError is ValueError, not an external-error text carrier. No logging.

## Sources and schema precedence, consulted11/11/2026

Public endpoint documented, NOT connected in stage A:
wss://api.derivws.com/trading/v1/options/ws/public . Public docs say no auth/OTP,
and account trades/balance are unavailable on that channel. This documentary
claim does not establish account reconciliation or other-process NO_BUY.
https://developers.deriv.com/docs/options/ws-public/
https://developers.deriv.com/docs/intro/api-overview/
https://developers.deriv.com/docs/workflows/
https://developers.deriv.com/docs/data/active-symbols/

Schema pin707875a0224442198f769e63ec1787f589450dfd (10/11/2026):
https://raw.githubusercontent.com/deriv-com/deriv-api-schemas/707875a0224442198f769e63ec1787f589450dfd/schemas/active_symbols_request.schema.json
https://raw.githubusercontent.com/deriv-com/deriv-api-schemas/707875a0224442198f769e63ec1787f589450dfd/schemas/active_symbols_response.schema.json
RequestSHA25672cc70c556e48f1cea442bc411d47337257167463b004ab5e9867b550f06bf6c.
ResponseSHA25691367694bbcad7af20088ce3a6463d4bfaf7b2bd6aba12df78a5ba95ee20e49f.
No schema is downloaded or imported at runtime.

https://developers.deriv.com/comparison/active-symbols/ agrees on the ten new
row fields. https://developers.deriv.com/migration/active-symbols/ has conflicting
older examples (pip/close_only/display_order, missing new fields). Pin wins for
shape; no legacy fallback. Neither schema guarantees our stricter forex profile.

## Stage B remains separately gated

Blocking I/O requires a dedicated spawn child, not the cooperative threadV1.
No new process or network exists in this module. Future contract must fix IPC
byte framing/caps without pickle or blocking partial-frame reads, process ready,
remaining request budget, error handling and close/cleanup evidence. Spawn and
allocation are not bounded by remaining budget. terminate/kill do not prove
reaping; still-alive child means CLEANUP_UNCONFIRMED, not STOPobserved. Parent
death, Windows/spawn/signal behavior, proxy isolation, compression/queue limits
and installed websockets17.4 API remain unvalidated. No imports of old source
runner/F16/HMAC/daemon transports as a shortcut. No fetch/credential/authorize/
account/proposal/buy/dependency install/build/deploy or main promotion.
