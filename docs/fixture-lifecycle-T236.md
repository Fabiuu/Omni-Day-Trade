# Fixture lifecycle evidence (T236)

Eight stdlib tests passed locally in addition to the 24 T234 tests:

- Crash (BaseException) after a buy request leaves durable reservation. Restart
  does not replay and a different decision remains blocked.
- Task cancellation while buy is pending leaves reservation, never a guessed loss.
- Two asyncio tasks for the same decision cannot buy/count twice.
- Two asyncio tasks for different decisions cannot overlap an active reservation.
- Two SQLite connections to the same fixture DB share that reservation.
- Remaining loss budget blocks the next full stake before the nominal loss cap.
- Segregated report sums only explicit fixture settlements, tracks uncertainty,
  leaves measured profit unavailable and makes no DB changes.
- Report rejects an unmarked DB.

These concurrency tests are deterministic tasks in one event loop, not OS process
crash injection, cross-machine stress or proof against malicious/infinite clients.
No live provider or model ran. The SQLite marker is not an isolation security
boundary. Arbitrary injected clients/strategies must actually remain offline.

`fixture_execution_report(conn)` is read-only. Its amounts are explicitly named
fixture_profit_total/fixture_gains/fixture_losses_total, while profit=None,
measured_trades=0, calibrated=False and broker_settlement_verified=False.
Reserved/uncertain cycles are not converted into zero-valued settlements.
No message, scheduled report, dashboard integration or measured ledger is added.

Commands:

    python -m unittest discover -s tests -p 'test_234*.py' -v
    python -m unittest discover -s tests -p 'test_236*.py' -v


Follow-up T238: the first concurrency tests relied on incidental event-loop
yields in asyncio.wait_for. On Python 3.12 a non-yielding fake completed both
cycles sequentially, so the blocked assertion failed. Production reservation
logic was unchanged. Tests now pause the first proposal on an explicit Event,
assert its durable reserved state, run the second call while paused, then release
and await settlement in finally. This tests overlap rather than scheduler luck.
