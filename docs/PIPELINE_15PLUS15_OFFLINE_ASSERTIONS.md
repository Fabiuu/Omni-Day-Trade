# Pipeline15+15, contracts4..7: offline transition assertions

10November2026 21:15BRT. Proposed next pure fixture step, not an operational gate or order. Prior contracts4..7 e89830e remain a review input, not accepted by silence. Product is forex eligible pairs,900s initial analysis,900s contracts, prepare next while one exposure pending. Current integration21dd131 is fixture-only; no runtime/provider/Windows deployment.

## Current decisions supersede old OPEN numerical notes

Prior settlement doc written18:24 says EMA/margin/WAIT pending. That is historical, not current: user17:21:29 accepted WAIT credit on verified executed loss;17:29:15 confirmed WAIT error on executed WIN;18:39 accepted10%margin,.03alpha,tieWAIT;18:55:16 accepted confidence0 excluded from quorum, error target.1, extra confidence0 removes both extras to policy9. Approved technical policy clamps.1..1 then quantizes12 half-even per canonical event. Quorum>=6 positive-confidence original9 only. Corrections canonicalized before original contract ordering; frozen decision weights do not replace current EMA replay weights. Receipt hashes/harness normalized finality flags do not prove provider authenticity.

## Minimal next increment proposed for review

A pure bounded deterministic transition reducer over a supplied complete fixture trace. No SQLite, timers, network, external sender, persistent lock, new order, API account, provider parser or authority. It models only distinctions/contracts and emits inert diagnostic intents with flagsFalse. A reducer must not call an existing sender because its state says RESERVED or SENDING. Later storage/transport ownership needs separate reviewed design/tests.

Use closed versioned fixture records with phase_id, knowledge_snapshot_id, parent IDs, fixed decision/account identity, explicit integer monotonic microseconds+epoch and UTC milliseconds. Pass expected DEMO account/profile independently of events. Clock epochs never mixed. Sort neither ambiguous events nor transitions by invented clocks. Complete supplied sequence order is harness truth, not network delivery proof. Bound trace length, payload bytes/depth/nodes. Public malformed input fails with fixed error code without input echo.

## Proposed state dimensions, not one misleading enum

Exposure: NONE_CONFIRMED_FIXTURE / RESERVED_FIXTURE / ATTEMPT_UNKNOWN / OPEN_FIXTURE / SETTLEMENT_UNKNOWN / SETTLING_FIXTURE. Preparation: INITIAL_ANALYSIS / PREPARING_NEXT / PROVISIONAL / FINALIZING / FINAL_FIXTURE. Stop fence: independent observed generation. Application: canonical outcome revision and ledger version fixture. Keeping dimensions separate allows STOP while still reconciling OPEN; preparation never frees exposure.

There is deliberately no operational IDLE or NO_BUY guarantee. NONE_CONFIRMED_FIXTURE only means a supplied trusted fixture assertion, never absence of real positions. Ledger/durable attempt/global exclusion remain unimplemented. A future persistent implementation may choose different states; this proposal must not harden them before review.

## Transition assertions before implementation

- INITIAL_ANALYSIS cannot reach FINAL fixture before900000000us of the same monotonic epoch. Clock mismatch, missing coverage/source fixture IDs, or inconsistent knowledge cutoff blocks, never defaults to fresh. Passing900s is necessary, not source coverage/warmup sufficiency or market advantage.
- PREPARING_NEXT may progress while exposure OPEN_FIXTURE/UNKNOWN. Output remains PENDING_PROVISIONAL with frozen parent previous_contract ID; cannot reserve/send/produce executable binding.900s elapsed, is_expired or a negative open MTM cannot finalize the previous contract.
- A new decision identity is(account,decision_id). signal/horizon/config/weight/memory fields are immutable under it. Reuse with changed fields is conflict, not a new admission. Receipt->at most1confirmed contract;contract->at most1receipt across supplied trace only.
- Finalization after a prior contract needs normalized expected terminal fixture, validated original terminal ordering extension, canonical application receipt and separately supplied account-reconciliation fixture. Missing any leaves UNKNOWN/SETTLING, no permission for next. Terminal/profit/credited-account assertions remain distinct.
- Initial no-prior-contract finalization uses an explicit independently supplied empty-account fixture marker and no fabricated settlement or parent. It is not proof the real account has no manual/external positions.
- RESERVED_FIXTURE records expected decision receipt and fence generation. BEFORE the hypothetical external-effect boundary, ATTEMPT_UNKNOWN records unique attempt_id. Crash before any simulated effect still leaves UNKNOWN unless independently supplied pre-send refusal fixture establishes the no-effect case. There is no retry just because response missing.
- Once an attempt crossed the hypothetical send boundary, duplicate delivery/restart/recovery is reconciliation-only. Accepted fixture binds opaque contract to original account/decision/direction; mismatches reject, never default BUY.
- A supplied OPEN fixture blocks all admissions for that account, including another symbol, known/manual/external positions. An empty or incomplete inventory fixture alone cannot clear UNKNOWN. Absence proof route is operational OPEN, not implemented by reducer.
- STOP observed at generation g prevents subsequent hypothetical-send intents under g or older. It does not undo a prior accepted fixture, erase journal/memory or abandon reconciliation. Re-arm is explicit trusted fixture with fresh generation, never implied by timeout/lease expiry/restart.
- Settlement correction replaces canonical economic outcome via trusted parent revision and replays current canonical weights over original terminal order; changing transport ID/kind/time/revision does not make another contract. Unknown parent/fork/unverified correction blocks affected materialization.
- A failed canonical application or pending account reconciliation cannot produce a new admission. Separate terminal and credited-account assertions; never infer credit from balance delta.
- All outputs include execution_allowed=False,purchase_gate=False,calibrated=False and source_gate=FIXTURE_ONLY. No in-memory result claims durable reserve/fence/exactly-once/global exclusion. Trace reconstruction is not a restart durability test.

## Negative trace matrix

900s minus1us versus inclusive900s; source time future; clock epoch change; PENDING BUY with attempted execution; expiry/MTM falsely labeled terminal; manual position during prep; duplicate decision different signal/horizon/versions; same contract different receipt; lost buy response; crash after attempt before simulated send; STOP before/after attempted boundary; lease timeout; duplicate terminal varying ID/kind/time; correction child before root/fork; application failure; account credit missing; restored incomplete trace. Every case stays blocked/inert or fails closed. Tests must compare full trace/state and rejection reason, not just a final boolean.

## Still OPEN after this proposed work

Provider terminal/profit/revision authentication, NO_BUY negative proof, global account exposure/manual concurrency, real personal DEMO eligibility/stake/payout/hours, sourceTTL/coverage/warmup/clock anchoring, durable atomic application and rollback protection, Windows/spawn/crash recovery, user activation authority. Public schemas and Linux fixture tests do not close these. Current sourceTTLFalse is an invariant, not a route to orders. Future consumer must revalidate live votes/sources at the final gate; freshness in current adapter is frozen at decision.

Request review of scope/state vocabulary/negative assertions before any reducer code. No implementation or folding permission is inferred from this document.

## Implementation review refinements21:50, still OFFLINE

- Terminal admission does not rely on the adapter's status-only canonical tuple. Resolve validated normalized outcome lineage with the existing scoreboard canonicalizer. Only won/lost currently have reviewed finality+realized-profit interpretation. sold/cancelled/refund/void/zero are blocked even when unscored or fixture_finalityTrue until a versioned economic interpretation is reviewed.
- Snapshot guards are keyed(account,contract); the canonical replay set is global and cumulative. New serial contracts append without losing prior outcomes/initial weights. Corrections retain that contract's exact receipt/execution/order and all prior revision records; replay canonical labels and EMA from the original initial weights. A known late correction is not a new exposure. Pending/conflicted materialization is separate from exposure, blocks admissions, and needs independent reconciliation. Failed correction cannot be cleared with the old hash.
- Revalidate materialization/STOP/current generation/receiptTTL at ATTEMPT, not only RESERVE. An economic change or conflict invalidates cached FINAL. The reservation keeps its old materialization fence for diagnosis and cannot emit after reconcile alone; a new validated current FINAL/fence is required. Current finalization checks canonical current weights, not frozen old decision weights. The present pure API may remain fail-closed on a stale RESERVED state rather than automatically cancel/rearm; no autonomous retry is added.
- Inventory is an independent account dimension (latest observed clock, positions, pin and conflict), retained during OPEN/SETTLING/UNKNOWN too. Reconciliation cannot choose an older empty snapshot over a newer manual-position observation. Equal timestamps with conflicting positions produce sticky conflict rather than selecting an empty winner. Newer fixture observations still are not an absolute account-global or provider truth guarantee.
- Warmup start must match the declared original initial checkpoint; replay cannot shift it. Preparing next phase changes preparation IDs only, not exposure. Boundary completion never overwrites a blocked reason with a success label.
