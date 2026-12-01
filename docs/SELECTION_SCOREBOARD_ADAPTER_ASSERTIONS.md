# Offline selection-to-scoreboard adapter: assertions before code

Status20:22,10November2026: DESIGN PROPOSAL awaiting independent review. No adapter, provider verification, persistence, runtime hook or order authorization exists. All results must remain execution_allowed=False, purchase_gate=False, calibrated=False. Existing selection and scoreboard are independent pure libraries. Existing gates1..7 remain open where documented.

## Trust boundary and receipt types

A selection receipt freezes the result of calling the real V2 validation and offline selector over trusted decision inputs. It carries exact scope (broker/forex/product/Rise-Fall/demo/symbol/900seconds/decision/signal/horizon/evidence-asof/weight-config-memory versions), effective policy9/11, configured canonical weights,11 ordered normalized vote snapshots, typed absence/stale reasons, confidence grid, receipt-clock epoch and trusted produced/dependency-cutoff identity. It binds source-evidence manifest and phase IDs without claiming they prove source freshness. Diagnostic winner/scores do not authorize execution; RESULT is the only directional decision field.

A separate trusted execution receipt supplies DEMO account scope, stable provider contract ID, explicit executed direction, exact profile/currency/duration, selection-receipt digest and execution-time evidence. It must represent confirmed execution, not SENDING/PENDING/UNKNOWN or an intention. The adapter does not manufacture that confirmation or discover it from a settlement. It never infers direction from votes or profit. A receipt may describe an offline fixture execution but must carry an explicit offline/harness designation, never imply authenticated DEMO evidence.

The settlement-normalization input is a third record. Expected scoreboard bindings derive from the frozen selection/execution receipts independently of the settlement record. Finality/realized-profit/correction-parent assertions still come from the trusted offline harness. A digest is integrity/identity only, not a signature, provider verification or authority. Persisting/atomically publishing receipts and later replaying them is out of scope until a durable ledger contract is reviewed.

## Proposed canonical serialization

Use an explicit versioned allowlist schema, not repr(), arbitrary object serialization or asdict on unknown types. Arrays ordered by original AGENT_IDS, fixed scope keys, canonical decimal strings (weights12 places, confidence grid6 places, exact score products up to18 places), exact integer timestamps and booleans of exact type. UTF8 JSON with sorted fixed keys and compact separators; no NaN, Infinity, negative-zero ambiguity, duplicate keys or defaulted missing fields. Reject unknown keys and overlarge/deep/cyclic inputs before copying/hashing. Digest SHA256 over a version/domain-separated canonical payload. Include schema version and calculation-policy version. Canonicalization is a proposed technical format, not a user decision or evidence signature.

## Assertions: selection freeze

- Recompute selection from raw records and trusted scope/config/weights before producing a receipt; reject caller-fabricated Selection with changed result, scores, policy or scope. Do not rely on frozen dataclass alone.
- Freeze11 ordered snapshots before an outcome exists. Outcome or correction cannot change a participant action/confidence/freshness/policy/weight version or an already validated terminal ordering extension.
- Any zero-confidence/typed-absent/stale extra removes BOTH extras; receipt records both removed IDs and precise cause. Configured original9 stay in policy even when unscored for absence/stale/zero. Denominator uses current configured weights of the effective policy.
- Legacy approve=False never becomes WAIT or SELL. Explicit valid V2 WAIT is deliberate, absence/error/analyzing is not WAIT.
- A NO_TRADE_QUORUM/TIE/MARGIN or CONSENSUS_WAIT receipt cannot be converted into an executed directional scoreboard binding, even when diagnostic winner is BUY or SELL.
- A fresh receipt cannot refresh an old produced vote/source/dependency cutoff. Missing/unverified clock epoch, phase or source freshness proof remains a gate failure, not default time0 or current time.
- Mutating original raw records/config after freeze cannot alter the receipt. Wrong versions, reordered/duplicate/unknown IDs, malformed confidence or mismatched scope reject before hash/result publication.

## Assertions: execution binding

- Confirmed executed direction must equal selection RESULT BUY/SELL and profile must match forex/Rise-Fall/demo/900seconds/symbol exactly. Mismatched direction/profile/account/selection-digest blocks binding.
- PENDING/SENDING/UNKNOWN/failed execution produces no scored contract, no terminal label and no IDLE/new-order permission. No automatic retry or NO_BUY inference is introduced.
- Missing provider contract ID, unbound account/currency or unknown execution evidence blocks binding. Two confirmed contracts claiming the same single-open decision are a conflict, not two training samples.
- An execution receipt cannot choose a different audience/account or authorize an order. No API calls or effects occur in this adapter.
- original_terminal_time is UNKNOWN at decision/execution. Keep the immutable decision/execution binding separate from a later trusted normalized terminal-ordering extension. Never use date_expiry as terminal time. Missing terminal ordering blocks scoreboard replay, not the earlier fixture receipt freeze.

## Assertions: settlement and correction

- Only a settlement matching the independently derived expected account/contract/decision/profile binding can enter scoreboard replay. The settlement cannot nominate its own expected binding, direction, participants or evidence pin.
- OPEN plus negative current profit, expired/settleable without finality, and sold/cancelled/refund/void/zero are not a realized expiry LOSS label. Existing scoreboard requirements and unscored policy remain unchanged.
- A correction retains original contract binding/snapshots/order and uses separate revision IDs with authenticated normalized parent lineage. Unverified/provisional successors cannot erase a prior canonical terminal. No external API revision feature is asserted by this design.
- Duplicate transport IDs, kind or timestamps cannot create another economic effect. Legitimate late originals/corrections replay the current corrected canonical set in original contract order; unknown parents/forks/order block affected publication.
- Raw directional accuracy and WAIT avoidance remain separate, with scored/unscored counts and reasons. Opposite direction without verified counterfactual stays unscored. No executed contract means no realized label or EMA.

## Scope and closeout

First implement only a pure offline serializer/receipt builder and binding conversion over explicitly trusted fixtures after review, with negative tests. No HTTP, storage, provider adapter, account-global lock, TTL-source verification, warmup completion, settlement authentication, execution sender or operational activation is included. Those require their existing contracts and separate evidence. Independent review, interoperability and exact-tree full regression are required before any fold. Main/REAL/deploy remain out of scope.

## Mandatory contract refinements from review20:22

The canonical digest covers ALL recomputable raw/trusted inputs AND recomputed outputs, not just selected fields: schema/calculation versions; canonical11 weights12 places; confidence6-place grid strings (finite float ingress via Decimal(str) before serialization, no float in canonical JSON); raw/normalized absence reasons; source fixture references; receipt TTL; validation times and clock unit/epoch; phase identity/type PENDING_PROVISIONAL versus FINAL_POST_SETTLEMENT; dependency versions/knowledge cutoffs. A source cutoff pin with no verified source TTL is explicitly fixture-only, never a gate pass. Unknown source publication/revision stays absent, not fabricated. Proposed serialization guard limits:32768 UTF8 bytes, depth8,4000 nodes,11 agent IDs; exact schema field sets, reject duplicate JSON keys before dict construction, cycles, subclasses, bool in numeric fields, nonfinite values and overflow before copying/hash. Exact booleans are permitted only for declared boolean fields. These numeric bounds are technical proposals requiring review.

Execution schema must explicitly include DEMO account scope, opaque provider contract ID pinned to the adapter profile (do not invent an ID regex), currency/money terms, execution timestamps with units/epoch, environment/profile and exact direction. Operational authority is a schema-level invariant False; rejecting a word by regex is not sufficient. All bounds/types are validated before hashing. Unknown money/time evidence remains missing, not0.

The adapter needs a SET-LEVEL pure validator, not just one-record conversion: within one supplied fixture batch one selection receipt maps to AT MOST one confirmed account/contract, and one account/contract maps to AT MOST one receipt. Duplicate identical bundles may deduplicate; conflicts reject the affected batch. There is no durable uniqueness guarantee across calls/restarts without a future ledger. Restart fixtures must make this limitation explicit and validate a supplied complete set, never claim persistence.

Current scoreboard Binding lacks config_version, memory_version, selection_hash, clock epoch and effective-policy ID. Return a frozen VERSIONED bundle(binding plus selection receipt plus execution receipt plus provenance), with revalidate and a separately versioned terminal-ordering extension. Do not silently drop those fields when converting to the existing Binding. Fresh/in_policy come only from the frozen validated envelope, not from outcomes or caller switches. Margin weights are READ ONLY decision history; EMA uses the CURRENT canonical replay weight, not the frozen old decision weight. Only effective available/fresh/confidence>0 votes score; no order means no realized label.

Additional negative assertions:
- Forged or mutated Selection RESULT BUY is rejected; build/revalidate calls select() on raw records and trusted inputs. A valid receipt hash from another account/profile/decision cannot bind.
- Same receipt assigned two confirmed contracts, or same account/contract assigned two receipts, rejects the SET even if each record individually validates.
- Outcome-supplied hash, votes, policy, source clock or execution direction cannot replace frozen provenance. Extra-zero fallback removes its healthy pair and both remain unscored.
- Confidence .30000000000000004, duplicate-key JSON, numeric bool, subclass, cycle, excess UTF8 bytes/depth/nodes reject before hash publication. Canonical payload survives decode/revalidation with identical digest, without asserting durable storage.
- RESULT NO_TRADE_* or CONSENSUS_WAIT with execution claim, or direction swap, cannot produce a binding. No confirmed execution means no binding, never default BUY.
- Missing normalized terminal ordering extension blocks replay; date_expiry/receipt time cannot fill it. Correction WIN to LOSS preserves the exact selection/execution receipts, policy and snapshots, replacing only canonical outcomes and replaying with current canonical weights.
- Unknown/stale source proof remains fixture-only/gate blocked. Every receipt/bundle/output has execution_allowed=False, purchase_gate=False and calibrated=False.

## Reviewed implementation profile refinements20:59

Fixture adapter schema pins phase_id, parent_phase_id, knowledge_snapshot_id and parent_knowledge_snapshot_id as explicit immutable hash inputs, separate from phase enum. Initial final fixture uses FINAL_INITIAL_NO_PREVIOUS_CONTRACT plus independently trusted initial_empty_pin and no fabricated previous settlement/parent. FINAL_POST_SETTLEMENT requires previous contract, settlement pin, provisional digest and explicit parent phase/snapshot. These references are harness assertions, not verification of provider lineage. Scope evidence_asof_ms must be <= phase validated_utc_ms; dependency cutoff <= both, and known publication <= cutoff. Unknown publication/revision remains null. Monotonic produced <= checked and receiptTTL30000000us are checked without comparing monotonic numbers against UTC.

Primary per-batch finalization identity is(account,decision_id), not signal/horizon. Those identifiers and all config/memory/weight versions remain frozen under the receipt; changing them never permits a second confirmed contract for the same primary identity. Different receipt for one account/contract rejects too. No cross-process/restart durability claim.

Numeric ingress0,0.0,-0.0 is canonical zero before Decimal conversion, producing identical semantic receipt/digest and EXTRA_ZERO_CONFIDENCE fallback. Negative nonzero is rejected, never clamped.

Binding participant.fresh is freshness FROZEN AT DECISION. The execution receiptTTL check compares executed_us-produced_us and does not refresh or separately revalidate every vote age at send time. This is not a pre-order live freshness gate. A future operational consumer must revalidate at the final execution gate after sourceTTL/cutoff/phase fencing is implemented and reviewed. Current source metadata stays FIXTURE_ONLY_NO_SOURCE_TTL_PROOF with authority flagsFalse.

All public entrypoints normalize malformed input to fixed AdapterError codes without echoing input, after exact-type/closed-shape/bounds validation before access or set construction. Profiles/IDs incompatible with the unchanged legacy scoreboard fail explicitly rather than normalizing opaque provider IDs.
