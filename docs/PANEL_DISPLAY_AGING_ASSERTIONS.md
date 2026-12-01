# PANEL_DISPLAY_AGE_V1: local display-only assertions before code

Status: proposed CLOSED contract for independent review, not implemented. Base integration5a0e91d. No UI rendering, hosted relay, auth, storage, HTTP, command, pairing, installer, provider/account access or runtime hookup. No main/deploy. New outputs always display_only=True, read_only=True, actions_enabled=False, execution_allowed=False, purchase_gate=False, calibrated=False.

Grounding: panel_snapshot_v1 contains snapshot.acq_age_s relative to snapshot composition and agent_view.age relative to view composition. Those times can differ. Neither envelope supplies a receiver monotonic epoch, authenticated composition timestamp or measured transit bound. boot_id belongs to PC stream identity, not receiver clock identity. The existing pure builder is preparatory, not a deployed relay.

## Input API and exact independent harness anchors

Proposed pure project_display(original_panel, snapshot_anchor, view_anchor). Original must pass the existing bounded closed panel_snapshot_v1 validator BEFORE any aging/masking. Reject a PANEL_DISPLAY_AGE_V1 output as input. Copy original into a distinct historical container without changing STOP/seq/boot/results/ages or re-signing/re-emitting telemetry.

Each anchor is independently either None or an EXACT record with keys:
{expected_epoch, observed_epoch, received_us, asof_us, transit_upper_us}.
- expected_epoch/observed_epoch exact str, nonempty ASCII[A-Za-z0-9_.-], <=64bytes, must match; they are independently supplied harness assertions, not read from boot_id. Mismatch is fixed INVALID_CLOCK, not a silently adopted new epoch.
- received_us/asof_us exact int (bool/subclass denied),0..2^53, asof_us>=received_us. A future receive/regression/overflow is INVALID_CLOCK. They are RECEIVER monotonic microseconds for this anchor only. Never subtract snapshot and view clocks. Never use wall time or datetime.now.
- transit_upper_us is None or exact int0..2^53: a harness-provided upper bound from the relevant source composition to receipt, including any pre-receive caching/delay. None means unknown, NOT zero. Zero is allowed only as explicit harness assertion, never a default.
- elapsed_us=asof_us-received_us, separately for snapshot and view. No claim this pure API can detect a lying anchor, reboot with same labels, restore/rollback or another process resetting receipt. Expected/observed equality and arithmetic are checks, not authentication. An anchor None means no trustworthy age progression for that component, hence UNKNOWN.
- Anchor values are not inferred from original panel fields, signatures or knowledge that a payload was received. Snapshot freshness never implies a known view anchor, or vice versa.

## Age intervals and status

Threshold30s exactly matches agent_view: exact30 is within bound, >30 is stale. Source ages remain validated existing numeric facts, not clock authority. Arithmetic uses an EXACT bounded rational derived from the coefficient/exponent of Decimal(str(value)), equivalent to Fraction(Decimal(str(value))); Decimal is used only to parse, never context-rounded addition/multiplication. Add elapsed_us/1000000 and transit_upper_us/1000000 as exact integer fractions. No binary-float arithmetic, fixed-precision Decimal sum, quantization or conversion to integer microseconds before classification. Numeric inputs must have exact built-in int/float type and be finite; JSON float string has bounded exponent down to -324, numerator/denominator bit length <=2048, and any derived age outside0..10^12seconds (10^18microseconds) rejects. Compare exact fraction with30 before display formatting. Display lower/upper canonical decimal-second STRINGS use up to6decimal places: integer divmod of fraction*1000000 rounds lower DOWN and upper UP, then formats integer micros without float/Decimal context. Exact30+1e-60 is STALE even if formatted lower is30 and upper30.000001. Missing age stays None. Unknown upper remains None.

For original age A and known anchor:
 lower=A+elapsed; upper=lower+transit_upper if the upper bound is supplied, else None.
- STALE if lower>30. This is provable even if transit is unknown.
- WITHIN_BOUND_FIXTURE if upper is known and upper<=30. This is a harness-bounded display classification, never live freshness/authentication or operating permission.
- UNKNOWN otherwise (including lower<=30 but upper>30, absent bound/anchor).
A missing/stale/unavailable original agent can never become a current vote; malformed original is rejected rather than hidden. With absent anchor, do not silently use A alone as complete age. Keep historical A available only in original_panel.

## Closed output shape (proposed)

{v:'PANEL_DISPLAY_AGE_V1', original_panel:<deep-isolated original>,
 display:{snapshot:{status,age_lower_s,age_upper_s,current_engine_state},
          agents:[{id,status,age_lower_s,age_upper_s,current_status,current_vote,current_confidence,current_reason_code}]},
 display_only:True,read_only:True,actions_enabled:False,
 execution_allowed:False,purchase_gate:False,calibrated:False}.

- All fields mandatory; no other keys. Snapshot status is UNKNOWN/STALE/WITHIN_BOUND_FIXTURE. current_engine_state is the original engine_state (or UNKNOWN when absent) ONLY for WITHIN_BOUND_FIXTURE, otherwise UNKNOWN. STALE never means STOPPED or proves disconnected. Do not add ONLINE/OFFLINE connection facts.
- Agent list exactly the nine IDs in fixed agent_view.AGENT_IDS order, independently of input order. The existing validator accepts a permutation; the projection indexes validated entries by ID and orders its display list by the fixed constant, while original_panel historical data preserves the incoming order. status is UNKNOWN/STALE/WITHIN_BOUND_FIXTURE/UNAVAILABLE. Original unavailable => UNAVAILABLE, vote/confidence None, age bounds None, current_status unavailable and reason unknown. Original stale always STALE and cannot revive.
- Compute agent age interval from original agent age and VIEW anchor, then combine global snapshot status: snapshot STALE forces every otherwise available agent STALE, snapshot UNKNOWN forces at least UNKNOWN, even view age0. Agent own STALE takes precedence over global UNKNOWN. Only snapshot AND agent WITHIN_BOUND_FIXTURE allows original observed current_status/vote/confidence/reason_code to remain in current fields. Otherwise current_status='stale' for STALE or 'unavailable' for UNKNOWN; vote/confidence None, reason_code='unknown'. Never use confidence0 for unavailable.
- STOP/state/epoch/pending, services/ws_connected, CPU/RAM/usage, sources health, results/weights/entries are ONLY in original_panel historical data. This slice emits NO current fields for them; it must not leave old `ok`/STOP confirmation/PnL looking current. No history is rewritten or reset, no current STOP/NO_BUY/finality/rearm inferred.
- Original panel <=existing24576bytes. Output <=32768 UTF8 JSON bytes, depth<=14 and nodes<=16000, exact types before serialization, no callable/raw prompt/URLs/extra fields. Derived strings/IDs/enums bounded. Fixed errors INVALID_INPUT,INVALID_CLOCK,LIMIT_EXCEEDED; never echo data/secrets.

## Idempotence, projection and tests

Same original+anchors => same output. Projection always starts from original source ages, not a previously projected age. Later asof on same trusted anchors can only increase age or degrade status; passing output as input rejects. The function is stateless: preventing caller rewind/re-receive reset requires a later durable receiver contract, not claimed here.

Required negatives before code acceptance: original malformed even when globally stale; inherited schema/type/size/cycle/subclass/NaN/future failures; separate snapshot/view anchors with different elapsed and epochs; None anchors/None transit vs explicit0; long bounded transit with zero elapsed => no fresh claim; lower30/30+epsilon and upper30/30+epsilon; exact positive float ages1e-60 and subnormal5e-324 plus elapsed30s classifySTALE (lower30,knownupper30.000001), and transit upper near boundary does not round to fresh; input agent IDs permuted yields fixed displayAGENT_IDS order while historical permutation remains; frame stale with agent age0; old stale never current; unknown/missing not0; overflow; output schema+byte limit; input/output alias isolation; same-anchor idempotence and two projections from original without double-add; expected/observed mismatch and regressing asof rejected; no datetime.now/network/disk/command. Exact full and independent review before any fold. Visual claims require later authorized UI rendering and pixel inspection, not this pure read-model.

Review still required before code, especially the exact rational limits, outward output strings and complete output enum contract. Revision2 explicitly replaces the rejected precision50 proposal and closes permutation ordering; no code began on the rejected contract. No source/wire format is changed by this proposal.

## Status addendum - 11Nov2026 00:15 BRT
Historical proposed/not-implemented labels above describe the pre-code contract and are preserved, not current readiness. Implemented candidate9a4c8a12071cf94b1e93450d442a2e5896923c12, offline foldfeaaed7035cf34ef3cd69876bf2e2803e4fa4387; exact tree8b1478a95d6258bfefcd85327b597953a4086d1c. Exact candidate full4444passed,2skipped,6warnings,8subtests,325.91s,rc0; independent review and specific offline fold OK. Scope remains pure fixture-bounded display-only, no UI/runtime/network/actions. Structural validator does not authenticate freshness or provenance; recompute original plus independent anchors. No Windows, installer or live acceptance implied.
