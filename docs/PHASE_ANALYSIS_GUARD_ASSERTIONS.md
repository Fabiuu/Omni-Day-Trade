# PHASE_ANALYSIS_GUARD_OFFLINE_V1

Scope: pure fixture trace reducer and tests only. No sender, provider, real account,
network, runtime clock, schedule, installation, Windows validation, or UI changes.
All execution/purchase/calibration flags remain false. A passing modeled timer is
not a live data-coverage claim or permission to trade.

## Required guard

- `start_us` is the original complete-trace checkpoint. It is not reset.
- New `phase_start_us` belongs to the accepted current phase/snapshot. Only a
  validated `analysis_start` changes it. Same current phase ID with a new snapshot
  is rejected. Rejected starts, repeats, STOP/rearm, economics and reconciliation
  do not restart it.
- Both `provisional` and `final` require at least 900000000 microseconds from that
  phase start in the trace clock epoch. Exactly 900000000 is allowed; 0, 1 and
  899999999 are blocked with `PHASE_ANALYSIS_INCOMPLETE` and unchanged state except
  diagnostic reason. Elapsed initial analysis cannot satisfy P2.
- Initial analysis still requires its explicit `analysis_complete`. A later
  phase does not need a new mandatory event, but its completion event obeys the
  same phase timer. Completion cannot demote FINAL or PROVISIONAL.
- Mature timers never bypass receipt clock/phase/snapshot/parent binding, future
  checked time, expected receipt presence, exposure, STOP, materialization,
  current weights or the separate 30-second admission TTL.

## Preserved negative and retimed fixtures

Before editing source the independent check ran the refined strict-xfail with
`raises=AssertionError` under `--runxfail`, plus a separate valid actual-behavior
canary. Result: exactly one literal required-guard assertion failed (actual
PROVISIONAL versus required PREPARING_NEXT), and the actual-behavior test passed.
The log, return code and old source hash were retained outside this candidate.
After the fix the xfail is removed and both scenarios directly require the block.

Serial fixture timing is explicit: `SERIAL_STEP=900000030`,
`SECOND_READY=READY+SERIAL_STEP`, P2/P3 start 900000000us before their fresh receipt
clock, final at receipt time+1us, reserve/attempt/accept/application/reconcile at
+2/+3/+4/+5/+6us. Serial boundary is a fixed `SERIAL_END`, never an implicit
retiming of arbitrary event inputs. Corrections at +40..+81us are relative to
SECOND_READY. Each new receipt has fresh checked/produced/received clocks;
execution times and terminal/outcome UTC ordering are asserted independently.
TTL stays 30000000us. Existing intermediate intent, exposure, pending, lineage,
ledger and correction assertions remain. EMA expectations for the serial paths
are literal 0.973000000000, 0.973810000000 and 0.946810000000.

The integrated acceptance scenario now waits exactly 900s from P2 start to its
fresh provisional, then applies terminal, correction, observed inventory,
reconciliation and a fresh current-weight FINAL. It retains the literal corrected
EMA 0.973000000000 and immutable bundle/history checks. This proves composition
inside the fixture model, not the complete product's 15+15 runtime operation.

The conflict/old-hash reconciliation canary now reconciles at the inventory's
actual +80us observation time, eliminating the earlier future-inventory confound.
It proves a conflicted correction cannot clear with the old hash; it does not
claim cryptographic authorization or generic resistance to old database copies.

## Explicit archive incompatibility

`pipeline_trace.VERSION` changes to `offline_trace_v2_phase_guard_us_complete100`.
Old calculation-version archives are rejected with `IDENTITY_MISMATCH` at the
meta check, without mutating their bytes. State decoding also requires exact
fields. There is no compatibility decoder, migration, old-backup rewrite or
backward-compatibility claim. Historical reads mean using the exact previous
source and environment. New archives remain HISTORY_ONLY and admission-blocked.
No memory or backups are removed or edited by this change.
