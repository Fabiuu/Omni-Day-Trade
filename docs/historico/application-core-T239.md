# Omni Day Trade local application core (T239)

`engine.application.core.OmniDayTrade` is a single finite, synchronous service
entrypoint composing existing SetupState/run_first_use, LocalEcosystemCycle,
DemoExecutionHarness, Supervisor and SQLite export/restore verification.
Nothing creates network clients, launches cloud jobs, installs software or loops.
All injected clients/fetchers must actually remain offline; flags cannot prove it.

CLI: `python -m engine.application fixture-status --root <existing-fixture-dir>
--environment demo`. It shows status only, does not activate collection or orders.
REAL is explicitly selectable but always rejected before setup writes. There is
no CLI that loads arbitrary Python factories or accepts credentials. The composed
run API is explicit and injectable; a live service/installer is not delivered.

Setup writes only `fixture_setup_state.json`, never a production setup file.
Fixture verifier success is not real account authentication. Terms cannot be
accepted by this API. Missing setup steps remain pending, live_ready stays false.
A collector partial/resource failure stops the flow before orders. An uncertain
contract stops the decision batch and remains unknown. Supervisor latches errors
without retry. Decisions must already be persisted/approved, with all gates owned
by their producer (T235 Orchestrator); no approval or history is fabricated here.
Batch size is bounded to 30 and the API is one-shot, not a scheduler/OS service.

The backup is an explicit **local plaintext synthetic SQLite snapshot** using
existing export_database plus bounded decompression/integrity_check of a restored
temporary DB. No encrypted backup, external upload, daily schedule, production
recovery proof or whole-root backup is claimed. Keep=3 in fixture_backups. Never
point this API at a live account/database. Report says sent=False/encrypted=False.

Output separates fixture states/profit from measured profit (always unavailable),
calibration (false) and live readiness (false). Empty batches are marked prepared,
not executed. A configured fixture cycle completing is not a ready product.
Paths reject symlinks at the root, DB and fixed output destinations, but this is
not an OS sandbox against concurrent malicious filesystem replacement.

12 stdlib integration tests passed locally (Python3.10), using real composition
modules, fixture source payload files, fake Deriv and resource samples. No network
or real authentication. B must review and validate under the pinned Python3.12
suite before integration. Existing T234/236 tests remain separate checks.


Review correction: a configured demo harness requires an explicit successful
`setup_results['deriv_demo'] == 'ok'` in this run, not an empty result or Google
verification alone. Empty verification reports `fixture_setup_not_checked` and
`setup_incomplete`, with no collection, order or backup. CLI REAL rejection prints
a short message and returns exit2, without a traceback.
