# R_100 read-only stream: offline plan, 2026-11-07

Status: proposed, not activated. Last live action remains the approved one-shot
candle read at 19:42:33 UTC. No collector, account, Windows installation or Render
service is changed by this plan.

## Answer and verified rules

A WebSocket is bidirectional: the application sends a subscription request once,
and the server then pushes updates on that same connection. Receiving each tick
does not require another outgoing history request or handshake. Stream traffic,
keepalive and optional cleanup still exist; this is not zero bandwidth or immunity
from rate limits. Reuse one connection and subscribe rather than poll.

Official limits https://developers.deriv.com/docs/limits/:
- All other WebSocket calls: 220/minute and 14,400/hour, both budgets apply.
- Proposal/open-contract/buy/sell share 360/minute and 14,400/hour.
- Balance/statement share 100/minute and 2,000/hour.
- Portfolio/profit_table share 30/minute and 1,500/hour.
- Ping is outside those budgets; 10 pings/second per connection is a maximum,
  not a recommended frequency. Our proposed interval is 30 seconds.
- These are reference limits the operator may change, not permission to saturate.
- No numerical cap for simultaneous connections or subscriptions was found in
  this page, the referenced best-practices guide or the reviewed endpoint pages.
  Do not claim unlimited. Counting scope for every inbound stream event is not
  spelled out on the limits page; do not invent a conversion to call budget.

The older FAQ recommends Server_Status/api_call_limits for current figures:
https://developers.deriv.com/docs/frequently-asked-questions
This was not queried live. Its current-endpoint compatibility is not validated;
we should not silently add a status request to a one-subscription pilot.

Best practices explicitly recommends one reused connection, subscriptions,
ping every 30 seconds, exponential reconnect backoff with jitter, req_id
correlation, checking every error and releasing subscription IDs:
https://developers.deriv.com/docs/best-practices/

Ticks schema and example: https://developers.deriv.com/comparison/ticks/
Request: {"ticks":"R_100","subscribe":1,"req_id":2}.
Tick quote/epoch/symbol are optional in the schema. Our reader must require them,
reject malformed/foreign/stale records, and never turn missing data into zero.
Use subscription.id to stop that single stream with forget. The migration page
contradicts comparison about subscribe:0; this plan only uses their shared value1.
https://developers.deriv.com/migration/ticks/

Terms 5.2 permits IP blocking/disconnection for excess traffic or feed abuse:
https://trade.deriv.com/terms-and-conditions/trading-terms
No public redistribution, browser interception, token, account access or orders.

## Recommended first pilot: exact permission scope

- Location: existing Codespace only, no paid services or keep-alive extension.
- One new connection to the already verified current public endpoint:
  wss://api.derivws.com/trading/v1/options/ws/public
- One ticks subscription for R_100 only, request above. No history seed, no
  simultaneous candle subscription, no contract query, no Server_Status call.
- Duration: at most 10 minutes from connect start, or 2,000 received frames,
  whichever comes first. Handshake timeout25s, first valid tick timeout25s.
- Ping once per30s on same socket; at most20 pings. No repeated data requests.
- At shutdown, at most one forget request if a validated subscription ID exists,
  with at most2s acknowledgement wait, then close within2s. If cleanup fails,
  close regardless. The process ends, with no scheduled restart.
- No reconnects/retries during this pilot. Any disconnect, schema/error/rate-limit,
  identity failure, clock problem, resource cap or timeout stops and reports.
- Validate offline first, then execute only after this exact scope is approved.
  The approval for the completed one-shot read does not cover this pilot.

## Bounded resources and failure policy

Network frame ceiling64KiB; websocket internal queue max4. Explicit application
queue max128 entries. Queue overflow stops instead of silently dropping evidence.
Retain at most512 normalized ticks in RAM (not raw JSON) and a600-candle ring;
the last current candle is separate and never treated as closed. These counts
are application bounds, not a promise of total process memory: interpreter,
transport and model allocations must be measured separately.

Pilot process RSS cap256MiB, captured-output ceiling5MiB, status log ceiling1MiB.
Watchdog stops when a cap is reached, not after unbounded accumulation. No tick
per second database inserts, raw tick file dump, API dump logging or cloud DB.
Persist only finalized complete local candles and compact health summary. Label
local tick aggregation separately from the broker's historical OHLC, and mark
initial partial interval or any interrupted minute incomplete, never fill gaps.
The tick stream pilot is transport verification, not a calibrated paper run.

Longer-run proposal, not yet implemented: SQLite keyed by endpoint/symbol/
granularity/epoch, one insert per closed minute, idempotent duplicate handling,
128MiB local data cap plus16MiB logs, minimum256MiB disk-free guard. Retention
could be30 days of candles with older daily gzip archives, but that requires an
explicit retention choice and backup verification before any deletion. Until
then stop at storage cap and ask; never silently delete user data. Do not
export every tick or duplicate the same feed in Codespace and Render.

For exact paper60s, later retain selected entry/expiry spot evidence and decision
IDs, not every tick forever. Quote provenance must stay separate from broker
settlement and payout. A nearest tick or OHLC close is not exact expiry evidence.

## Freshness, clock and safety

Monotonic last-frame watchdog; tick age measured against timezone-aware UTC.
Proposed maximum tick age10s and future skew2s; stale or out-of-order data stops
this pilot. Publish both source epoch and received_at, never claim a measured
network delay when the clocks are not independently synchronized. No-frame10s
stops even if pings work. A boundary crossing closes a local candle only when
continuity and full coverage are evidenced; a disconnect creates a gap marker.
One reader owns subscription; unknown subscription IDs or foreign symbols stop.
Kill-switch is always available and all entry/order paths remain disabled.

## Later steady-state reconnect proposal, NOT pilot authority

On transient transport failure: immediately pause signal/paper entry, close old
socket before another connection, wait30s/60s/120s plus0-10s random jitter,
maximum3 new attempts per hour, then latched stop pending review. Resubscribe once
per connection only after the old one is closed. Never double subscriptions.
Any429, rate-limit,403, challenge, identity/layout/schema error, invalid input,
clock fault or resource exhaustion latches stop without retries. This deliberately
more conservative proposal is not the vendor's numeric limit. Historical gap
backfill would require its own bounded scope, not an automatic unbounded loop.

## Acceptance criteria

One socket and one subscription only; validate real tick schema and identity;
observe several full minute transitions; demonstrate stale/overflow kill-switches
offline; report event count, elapsed time, RSS peak, disk bytes, gap count,
closed/partial candle counts and actual failure reason. Report cannot call this
continuous production service, model training, verified contract outcome or
zero-risk API use. Remaining deployment durability and Render free-tier behavior
need current account/plan inspection before any deployment recommendation.

## Offline implementation checkpoint T128

Pure state machine: `engine/data/current_public_stream.py`; finite runner:
`scripts/pilot_current_public_stream.py`. Neither connects at import. The runner
requires `--execute-approved-ten-minute-r100-pilot` and a fresh output path.
It makes one connection/subscription, bounds incoming frames/bytes, sends30s ping,
requires exact identity/echo, stops on faults and attempts forget once before close.
Unit transport uses injected fake sockets and verifies no retry on API errors or
disconnect. Process RSS is sampled, not an OS hard cgroup guarantee. Pilot output
is bounded; no raw tick dump. Future robust deployment would use OS resource
limits and independent process watchdog, not claim sampled RSS makesOOMimpossible.

ReviewT129 found no valid new defect: first minute exclusion is intentional,
missing echo keys short-circuit before direct indexing, and encoded-byte size is
checked after a cheap character-length guard. These behaviors are covered by
adversarial tests. No proposed false fix was applied.

Independent transport reviewT130 found no additional blocking defect. Its claim
that sampledRSS cannot exceed the threshold is too strong: only an OS hard cap
would guarantee that. The implementation explicitly targets LinuxCodespace;
ru_maxrss isKiB there, not portableWindows/macOS instrumentation. Review noted
the602soutertimeout can classify a cleanup timeout as transportfailure even after
600sof valid data; preserve actual elapsed/tick counts instead of hiding that.
The two-second shutdown allowance is not permission to keep ingesting after600s.
Full offline suite at this checkpoint:1491passed,2existingwarnings.

## Real pilot outcome: 2026-11-07 19:48:06 to19:58:06UTC

Completed under the separately approved ten-minute scope. One connection, one
R_100ticks subscription,19pings,301ticks/320frames,88,227payloadbytes. Oneforget
acknowledgedtrue, socketclosed, processended; no retry/reconnect/order/token.
Total elapsed600.151seconds includingcleanup. Firsttickarrived0.427secondsafter
processstart; this is not a verified source-to-user latency measurement.

Tick fields observed:ask,bid,epoch,id,pip_size,quote,symbol. Envelope:
echo_req,msg_type,req_id,subscription,tick. Guards detected no duplicate,
out-of-order,foreign-symbol,stale>10s,future>2sorAPIerrors in this run.
Nine complete local1mcandles retained, first partial interval excluded and last
open interval not flushed. They are tick aggregates, not brokerOHLCcomparison,
contractsettlement,payout,modelaccuracyortrainingdata certification.

RUSAGE peak29,184KiB (~28.5MiB); psRSS samples reached29,560KiB (~28.9MiB).
These are different measurement surfaces and Linux-only pilot data. Do not claim
a Windows whole-app memorybudget or subsecondnetworklatency.88KBis inbound
JSONpayload only, excludingTLS/TCP, not an all-market bandwidth estimate.

Reportfixture:tests/fixtures/public_market/r100_stream_pilot_20261107.json.
Tests validate reportshape/provenance/finitecounts, not rerun a liveconnection.
The pilot is complete and inactive. Continuous operation, persistence/retention,
backfill, reconnect and multi-symbol subscriptions still need separate scopes.
No further live call was made to verify this report.
