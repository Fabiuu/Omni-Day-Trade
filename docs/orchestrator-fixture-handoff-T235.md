# Orchestrator fixture handoff (T235)

Explicit `fixture_execution_harness` option routes an approved AUTONOMOUS_DEMO
Decision into T234 only after the existing history/vote, risk, external model,
running and final freshness/running revalidation gates. It is not a fallback:
an executor cannot coexist, and the harness must use the same isolated DB.
OBSERVE never sends even to this fixture sink. Nothing enables this by default.

The sink logs `fixture_cycle_result`, not `cycle_result`. It never manufactures a
Result with measured profit, updates agent_scores, seeds accuracy, or labels a
fixture as calibration. Existing decision approvals can be exercised with
synthetic historical rows in tests only; that is not measured historical evidence.
The actual production history gate is unchanged. No fixture bypass was added.

Tests use the real Orchestrator with synthetic candles/history/model snapshot
files and injected fake agents/client, covering absent/losing history, missing
models, stopped engine, REAL client, observation mode, risk stop and settlement.
No network, account authentication, provider call or demo order was performed.

Validation ran in the pinned dependency environment (Python 3.12 venv): the 9
scenarios pass under pytest and the full suite stays green (2540 passed,
1 skipped). During validation the stopped-scenario assertion was corrected: a
stopped engine skips the active phase, so no decision row persists at all.
