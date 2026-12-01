# Offline execution composition and candle replay (T234)

Scope: no provider/client factory, no activation, no CLI, no install, no live
orders. Uses injected **fixture-only** clients and a deliberately marked isolated
SQLite DB. The marker is an accidental-use guard, not proof a client is offline.
A malicious client can lie about its attributes. Do not inject a live transport.

## Execution harness

`engine/jobs/demo_execution_harness.py` reuses Executor, RiskManager and
`guard_deriv_client`. It requires an approved persisted Decision, the same stake
and payout, positive finite stake, aligned supported binary duration, explicit
virtual session callback, constant VRTC identity and exact demo environment.
The callback is a test contract, not a real Deriv authentication test.

Each cycle reserves its decision durably before effects. An unfinished or
uncertain cycle blocks subsequent cycles, also after restart. Repeat decision IDs
cannot buy again or count a second outcome. No automatic reconciliation or reset
exists. Config/account changes on the fixture DB fail closed. The ledger's budget
is session-scoped and never resets at midnight. This is conservative, not a full
production daily ledger. A new fixture DB starts a separate test, never a demo
profit history. Concurrent reserves use a SQLite write transaction.

Every request revalidates session, then passes through the existing demo guard.
Responses require explicit proposal identity/price, buy identity/price/time and
terminal settlement bound to that contract, with explicit finite profit/time.
Expiry alone, missing profit, invalid contract or exhausted read budget become
uncertain, not zero profit. Maximum 5 settlement reads by default (config 1..20),
with a 2-second cooperative async timeout per request. A client that blocks the
Python event loop or swallows cancellation is not forcibly terminated. Unknown
buys are not retried. Budget includes possible full stake loss before buying.

Accounting tracks only **fixture_profit** in `demo_fixture_cycles`. Output's
`profit` stays null, `broker_settlement_verified=False`, `calibrated=False`.
Scoreboard updates are disabled. Existing Executor order/journal writes occur
only in the isolated fixture DB and must never be imported as measured history.
No global Executor behavior is modified. The earlier unguarded Executor concerns
remain outside this new entrypoint; this patch is not a production activation.

The integration test executes real Favor/Contra classes with a fake LLM, then a
fixture-only approval handoff into an already-persisted Decision. It does NOT run
the full Orchestrator or replace its historical-accuracy/model/news gates. Those
gates cannot honestly approve synthetic history as measured accuracy.

## Collector replay

`engine/backtest/collector_sqlite_harness.py` opens an existing SQLite DB with
mode=ro; supports R_100 M1 and 64..512 contiguous, valid, closed candles. Uses
BacktestRunner interpolation simulation, 500ms delay, zero slippage, 60s duration.
Strategy receives past closed candles only, never future history from harness.
No model/client is constructed. No monetary result, payout or break-even flag is
exported. Direction hit rate/Wilson bounds describe only the OHLC interpolation
proxy, not tick settlement, demo win rate, profitability, calibration or live
readiness. Arbitrary injected strategies must themselves be offline/past-only.

There is no interval between wait_result reads: the default budget is five
immediate reads. Fixtures should return a terminal response immediately. This
harness does not prove readiness for a real authenticated demo account.

## Local validation

`python -m unittest discover -s tests -p 'test_234*.py' -v`

24 tests passed with stdlib only. Synthetic SQLite and fake responses only.
Full existing pytest suite was not run: pytest absent in this local environment.
Previous full suite evidence at base 8bcb44b does not validate these additions.
Codespace stays stopped. No network/provider order, real or demo, was sent.
