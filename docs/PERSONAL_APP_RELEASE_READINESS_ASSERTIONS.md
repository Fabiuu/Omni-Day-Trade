# PERSONAL_APP_RELEASE_READINESS_V1 - proposed offline diagnostic contract

Base: feaaed7035cf34ef3cd69876bf2e2803e4fa4387. Contract review required BEFORE code.
Scope: pure Python diagnostic for the FULL personal-PC application plus private monitoring panel, not the old lightweight collector/bridge. No build, download, install, filesystem read/write, subprocess, clock, network, UI, account, provider, runtime hookup, command, deployment or release action. No dependency added. Main untouched. This is a report of supplied evidence claims, not a verifier of Windows, permissions or artifact trust.

## Why this slice
portable/windows_manifest.py reports a static closure of eight collector/bridge entrypoints, status source_plan_not_build. It does not describe the complete local motor or establish an installer. Older host-PC/Render/synthetic-symbol plans are historical, not execution instructions. Current direction: manual-start personal-PC application with private monitoring; forex/15-minute selection policy remains unchanged. Do not assume hardware, Windows version/architecture, Python target or hosting availability from old plans.

## Closed pure API
assess_personal_app_release(expected_identity, evidence_records) -> report.
expected_identity is an EXACT dict with exactly {commit, tree, target_id}. commit/tree are exact built-in str of 40 lowercase ASCII hex characters; target_id is 64 lowercase ASCII hex, independently supplied identifier for a future target specification. It is opaque here: equality is not authentication, and this API cannot attest that it describes the actual PC. No default identity, current git lookup or inference from evidence.
evidence_records is an exact built-in list of 0..10 exact dicts. Each record has exactly:
{gate, profile, commit, tree, target_id, artifact_sha256, outcome, execution_platform}.
- gate: one of ten fixed GATE_IDS listed below, no duplicates. Input order arbitrary; output fixed GATE_IDS order. Missing gate is UNKNOWN, never an implicit pass.
- profile: exact enum PERSONAL_FULL_APP or LEGACY_LIGHTWEIGHT_COLLECTOR. The latter can be represented as evidence but can NEVER satisfy any full-app gate. No conversion from existing source_lightweight, release_ready, install_allowed, or arbitrary booleans.
- commit/tree/target_id use the same exact formats as expected_identity. Their mismatch gives this gate BLOCKED/IDENTITY_MISMATCH, even when outcome is PASS. Never silently adopt a new identity.
- artifact_sha256: exact 64 lowercase ASCII hex characters naming the evidence artifact, not the application by implication. This function does NOT read the artifact or verify its hash/content, authorship, existence, signature or claim. It is a traceable supplied identifier only. A hash alone proves none of the gate requirements.
- outcome: exact enum PASS, FAIL, UNKNOWN. A passing record is only a harness assertion by the caller, not acceptance evidence established by this function.
- execution_platform: exact enum WINDOWS or OFFLINE_STATIC. Gates requiring observed Windows evidence below cannot be satisfied by OFFLINE_STATIC. No OS detection or execution.
All values must have exact built-in types. bool/subclasses/tuples/custom mappings/NaN/callables/cycles/Unicode lookalikes/unknown keys/extra gates are rejected, not normalized. No raw content, URLs, paths, logs, prompts, exception details or secrets accepted/echoed. Pure JSON input bounded to8192UTF8bytes, depth4, nodes512 including keys; reject oversized strings before serialization. Errors fixed INVALID_INPUT or LIMIT_EXCEEDED, without supplied data.

## Fixed full-app gates and what a future evidence artifact would need to establish
GATE_IDS in this order:
1. full_app_source: complete intended personal-PC engine/agent/storage/launcher source coverage and immutable identities, not the eight-entry lightweight collector closure. OFFLINE_STATIC allowed as a supplied claim.
2. dependency_runtime_lock: exact runtime/dependencies/transitive/native components/licenses for the intended app, no unpinned fallback or secret-bearing payload. OFFLINE_STATIC allowed as a supplied claim; no version chosen here.
3. windows_runtime_acceptance: imports/native dependencies and launch on the actual authorized Windows target. WINDOWS required.
4. manual_lifecycle: manual-only start, single instance, close/hide/restore/exit behavior, no autostart and clean worker ownership on actual target. WINDOWS required.
5. resource_budget: measured whole-process-tree CPU/RAM against the owner's applicable actual-PC budget, not old invented percentages. WINDOWS required.
6. backup_restore: non-destructive restore verification of required durable app data on the authorized target; memory/history retention preserved. WINDOWS required.
7. private_panel_access: correct private monitoring audience/authentication and isolation; not a public link or a mock alone. WINDOWS required for this full personal-app acceptance claim. This diagnostic neither accesses nor authenticates a panel.
8. display_receiver_wiring: actual app-to-private-panel composition/receiver/freshness/unavailable behavior, no old historical state shown as current or action permission. WINDOWS required; pure PANEL_DISPLAY_AGE_V1 tests alone cannot satisfy it.
9. offline_operational_guards: backend/executor REAL/purchase/action gates remain blocked in the supplied full-app fixture; settlement/history claims are not provider finality. OFFLINE_STATIC allowed as a supplied claim.
10. package_inventory: final full-app artifact allowlist, sizes/hashes, exclusions of secrets/memory/private logs, license notices and exact binding to the intended sources/runtime/target. OFFLINE_STATIC allowed as a supplied claim. This slice creates no package.
These descriptions define the scope that future review must establish. The API cannot inspect artifact semantics. A caller can lie in a structurally matching PASS record. Do not describe matching records as verified or satisfied gates.

## Classification and closed output
For each gate produce exactly {gate, status, reason, artifact_sha256}:
- absent record or outcome UNKNOWN: UNKNOWN/NO_EVIDENCE or UNKNOWN/REPORTED_UNKNOWN respectively; absent artifact None, otherwise the supplied digest.
- profile LEGACY_LIGHTWEIGHT_COLLECTOR: BLOCKED/WRONG_PRODUCT_SCOPE.
- identity mismatch: BLOCKED/IDENTITY_MISMATCH.
- required Windows gate with OFFLINE_STATIC: BLOCKED/WINDOWS_NOT_OBSERVED.
- outcome FAIL: BLOCKED/REPORTED_FAILURE.
- otherwise PASS: REPORTED_ONLY/UNVERIFIED_PASS_CLAIM.
Precedence: wrong product, identity mismatch, wrong platform, reported failure, reported unknown, reported pass. Missing handled first. Contradictory supplied records do not hide stronger blockers. A valid record with wrong identity must not become UNKNOWN simply because its outcome is UNKNOWN.
Output exactly:
{v:'PERSONAL_APP_RELEASE_READINESS_V1', expected_identity:<deep copy>, gates:<fixed10rows>, status:'BLOCKED', reason:'NO_INDEPENDENT_ACCEPTANCE', verification:'CALLER_ASSERTIONS_ONLY', release_ready:False, install_allowed:False, build_allowed:False, deploy_allowed:False, execution_allowed:False, purchase_gate:False, actions_enabled:False, calibrated:False, read_only:True, display_only:True}.
Even ten matching PASS claims leave global BLOCKED, all permission booleans False and every gate REPORTED_ONLY. There is deliberately no READY/verified route in this contract. Permission is not a boolean the caller can turn on. No artifact authenticity, actual Windows verification or independent review is invented. No aggregate pass percentage or readiness score.
Provide a closed-output validator for shape/constants/order/types/enums/cross-field consistency, clearly named/documented as structural only. It does not attest that a caller obtained the output by evaluating real records. Evaluate from independent inputs, never accept the report itself as evidence_records. Same inputs yield the same output; returned identity/rows have no mutable aliases. Output <=8192UTF8bytes with same exact-type bounds.

## Required acceptance tests and proof limits
Empty input yields ten UNKNOWN plus global BLOCKED. Single/all ten PASS fixtures yield REPORTED_ONLY, never permission. Each gate has missing/PASS/FAIL/UNKNOWN fixtures and exact output assertions. Legacy lightweight PASS on all ten gates never appears accepted. Each commit/tree/target mismatch is BLOCKED regardless of outcome. OFFLINE_STATIC on each Windows gate blocks even PASS. Precedence tests cover simultaneous mismatches. Permutation deterministic, duplicates/unknown gate closed, input/output aliases isolated. All enum/identity/digest/type/subclass/Unicode/extra-key/limit/cycle negatives. Output flag/enum/reason/order/digest tampering rejected structurally. A test explicitly demonstrates that invented but structurally valid claims remain only REPORTED_ONLY and global BLOCKED; hashes do not authenticate. No imports of launcher/runtime/application modules needed. No network/files/subprocess/clock or target/host choice.
Patch and hash, independent review, exact full against its candidate tree, then specific offline fold OK. No main. No claim of Windows or installer readiness. Keep original negative evidence.

## Proposed changed files after contract approval only
portable/personal_app_readiness.py; tests/test_personal_app_readiness.py; docs/PERSONAL_APP_RELEASE_READINESS_ASSERTIONS.md (this contract plus append-only outcome); append-only status correction to docs/PANEL_DISPLAY_AGING_ASSERTIONS.md noting its implementation/fold/full and unchanged scope. No existing production source changes. No automatic regeneration of old source manifests or old architecture docs.

## Independent pre-code review precisions - 10Nov2026 23:55 BRT
Approved for pure module/tests/docs. Final precedence above is normative: WRONG_PRODUCT_SCOPE, IDENTITY_MISMATCH, WINDOWS_NOT_OBSERVED, REPORTED_FAILURE all win before outcome UNKNOWN. Test UNKNOWN together with each blocker. The earlier classification bullet mentioning outcome UNKNOWN does not override that precedence.
The structural validator receives only the report, not profile/platform/outcome/source records. It checks closed fields, permitted status/reason/digest pairs, constants, order and exact types. It cannot attest the causal reason of a row, recompute assess equivalence or prove artifact meaning/authenticity. A valid report is never evidence input and never authorizes build/install/deploy/publish/backup or any other effect. Global remains BLOCKED and permission flags False even with ten PASS claims.

## Append-only entrypoint delta: FOREX_PERSONAL_APP_OFFLINE_REHEARSAL_V1
scripts/forex_offline_rehearsal.py is a dedicated finite manual consumer for a
fixed synthetic forex900s scenario through directional_adapter/pipeline_tracev2/
fixture_archive. A new disposable root is mandatory; it neither reads nor updates
production data, existing archives, memory or backups. The resulting summary is
not evidence input for this readiness API and satisfies none of its gates. All
global readiness/build/install/deploy/execution/purchase flags remainFalse. This
is not runtime15+15, live/providercoverage, NO_BUYreal, Windows acceptance,
durability or globalexposure validation. See FOREX_PERSONAL_APP_OFFLINE_REHEARSAL.md
for the manual command, exact refusal behavior, partial-artifact retention and
scope. No legacy executor/harness/provider wiring was added.

## Append-only owner delta: PERSONAL_FOREX_NO_BUY_SESSION_V1
A dedicated finite RAM-only worker owner now demonstrates manual start -> observed
WAITING_FOR_VERIFIED_INPUT -> local STOP request -> worker acknowledgment/finished
-> bounded native join and not-alive check. Missing market inputs remainUNAVAILABLE
and exposureUNKNOWN, including restart. It does not import legacy/core/F16/provider/
executor/LLM, load fixture history as live state or connect to the panel. It is not
24/7 operation, runtime15+15, global single-instance/exposure, providerNO_BUY or
Windows acceptance. A non-cooperative non-daemon worker can prevent process exit;
join timeout is not a hard-exit guarantee. No readiness gate is satisfied and all
release/build/install/deploy/execution/purchase flags remainFalse. See
PERSONAL_FOREX_NO_BUY_SESSION.md for exact signal/deadline/partial-file semantics.

## Append-only catalog delta: PUBLIC_CATALOG_RECEIPT_V1 stage A
Pure OFFLINE_TEST_BYTES receipt supports exact full/id1 correlation, bounded JSON,
existing forex-only profile and a chained local60s receipt window. checked_us
regression against the preceding evaluation is refused; caller clock/epoch facts
are not antitamper. Non-forex rows are classified only by market:string, not
validated against all official row fields. No acquisition occurred. SourceTTL,
account/900s eligibility, execution and readiness flags stayFalse; globalBLOCKED
is unchanged. StageB process/IPC/transport remains separately gated, never wired
to the cooperative session thread. See PERSONAL_FOREX_PUBLIC_CATALOG_RECEIPT.md.

## Append-only catalog delta: PROCESS_V1 stage B OFFLINE implementation
Process ownership/regular-file IPC/configured transport is tested with owned fake
children and local loopback only. First public fetch remains unapproved. Final
checked timestamp follows A validation/recheck; pending signals/late/forced exit
never grant success. Unconfirmed owners retain handles across exception/CLI and
cannot launch another child. READY is checked against cross-process monotonic
observations before GO, not a Windows or antitamper proof. Queue is flow-control,
fragments per message, automatic PONG still possible; control frames don't renew
the parent deadline. A remains OFFLINE_TEST_BYTES, fake outer TEST_TRANSPORT_ONLY.
No acquisition/account/sourceTTL/providerNO_BUY/Windows/24x7/parentcrash acceptance;
readinessBLOCKED and all purchase/execution gatesFalse unchanged. See process doc.
