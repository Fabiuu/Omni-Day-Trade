# OmniDayT local-first requirement

Owner decision received 2026-11-07 at18:48 Sao Paulo: final product must not
depend on Codespace. Everything now running there must be capable of running
inside the Windows product locally. Use remote cloud only where necessary
for AI APIs, approved data sources and Deriv. UI/installer remain last; do not
cloud jobs on demand, not resident on the PC and not running24/7. This focused
PRD requirement is not a complete PRD/TRD.

## Required final architecture

- Local manual-start Windows application owns engine, SQLite history/journal,
  evidence validation, RSS/source cache, model job ledger, health, backup,
  snapshot ingestion and agent orchestration. No Codespace always-on backend.
- User data/cache/models/logs/config paths come from a project-specific Windows
  user-data directory. No /workspaces, /tmp, developer venv or browser cookies.
- Local IPC/API loopback by default. Remote calls only to approved services,
  with TLS, timeouts, denial latches and explicit source/model scope. Remote
  AI endpoints are optional capabilities with missing/offline states, never
  hidden dependency on a development machine or its secrets.
- The PC-cloud bridge is optional for selected remote APIs/jobs, not a
  mandatory relay through Codespace. Offline local evidence, import, UI and
  safety controls work without that relay. Missing fresh quotes/model output
  must abstain, never pretend offline data is live.
- Windows process lifecycle must stop child jobs safely, enforce resource and
  call ceilings, recover storage and preserve provenance without a Unix shell.
  No auto-start with Windows or system/network/company-folder changes.
  The local application submits only an approved, bounded snapshot when needed
  and consumes the validated result alongside other sources. They are not
  resident local models and do not require a24/7remote model process.
- Cloud runtime/provider is NOT chosen or approved. Hardware/terms/license
  incompatibility is an explicit unavailable state, not a downgrade to an older

## Heavy cloud jobs on demand (owner update18:52)

The PC owns orchestration, job ledger, input validation, source cache, output
validation and decisions. Only heavy model execution moves to an approved
remote worker. The software must continue with explicit model-unavailable
states when the cloud is down; it must never invent output or fresh evidence.

Required design before implementing transport/worker:
- Exact asset/product/duration, provenance, input digest and freshness scope;
  minimal authorized payload, never credentials or unrelated PC files.
- Bounded queue, job identity/input deduplication, one-heavy-job resource policy,
  actual provider/host quotas, deadline and cancellation. No hidden paid fallback.
- Authenticate transport/results; reject stale, mismatched, replayed or malformed
  output. Preserve model/version, generation time, input digest, budget and errors.
  context need not recalculate on every candle. Cache only within explicit TTL.
- Existing ledger/bridge contracts are preparation, NOT a deployed cloud worker,
  dispatcher or end-to-end execution. No new runs/account/install are authorized.

Runtime review, official pages checked2026-11-07:
- Oracle Always Free A1 is the candidate for an actual application/job VM: current
  docs give ARM2OCPU/12GB total,1500OCPU-h/9000GB-h monthly. Capacity may be
  unavailable and idle VMs may be reclaimed. Requires card identity verification
  with possible temporary authorization. No signup without owner approval;
  ARM dependency compatibility and applicable contractual/use scope still need
  validation. General VM capability is NOT specific trading permission.
  https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
  https://www.oracle.com/cloud/free/
  on unrelated web services/external UI/SSH. Do not use it as automated app backend.
- Kaggle has finite notebook sessions and personal/noncommercial terms plus ML
  resource restrictions. Research batch capability is not approval for a permanent
  or automated trading service. https://www.kaggle.com/docs/notebooks
  https://www.kaggle.com/terms and https://www.kaggle.com/aup
- Codespaces is development/testing, not production-facing hosting.
  https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features
- New HFcompute Spaces require a paid plan even though CPU Basic has no hourly
  charge, and freehardware sleeps. Not a universally100%free approved runtime.
  https://huggingface.co/docs/hub/spaces-overview
  https://huggingface.co/docs/hub/spaces-gpus

shows120hCPU-S,0consumed,0credits; best candidate, not executed. Lightning signup
is disabled; Saturn SSO account exists but quota is inaccessible behind an
organization modal. See cloud-runtime-onboarding-2026-11-07.md. No free runtime
has yet passed all license, architecture, budget and end-to-end checks. Do not implement as if a cloud provider were already chosen.
are separate: free VM does not imply free/infinite model API calls.

## Local data and private backup (owner update18:58)

Collection, documents, history, spreadsheets, source ingestion and accumulated
learning state stay local wherever feasible. Only heavy model execution moves
to approved cloud jobs. Private Google Drive is an encrypted backup destination,
not primary storage or remote collection. See drive-backup-design.md for scope,
OAuth/key recovery gates and proposed durable upload flow. No upload is enabled.

## Current portability gaps found in source

| Area | Assumption today | Required closure |
|---|---|---|
| ops/orchestrator.sh,watchdog.sh,bootstrap-codex.sh | bash,setsid,pgrep,/workspaces,Unix venv; developer automation | exclude from product; replace actual lifecycle with native app supervisor |
| scripts/setup.sh,download_models.sh,fetch_deriv_schemas.sh | shell install/download steps | Windows-native explicit setup/resource download flow, no shell requirement |
| scripts/miro_probe_support.py | /tmp,venv/bin/python,start_new_session,os.killpg,SIGKILL | Windows worker/job object cancellation, sys.executable/config paths; preserve budget/audit |
| scripts/benchmark_backend.py | sched_setaffinity/preexec_fn,Unix killpg,/workspaces model venv | Windows-specific benchmark/resource limiter; actual acceptance on authorized hardware |
| scripts/check_news_sources.py | hardcoded /workspaces/omni-t70 import | project-relative import; development-only until fixed |
| engine/ops/backup.py | os.fchmod; Unix permissions not Windows ACL | Windows-supported private temp/ACL handling and restore test; AEAD remains required |
| engine/bridge/pc_cloud_bridge.py | Linux flock/O_NOFOLLOW; msvcrt fallback prepared | real Windows lock/reparse-point tests; dispatcher/transport/ACK not connected |
| Local API/paths | default relative data dir; project root passed by caller | fixed trusted Windows data root, loopback start/stop, no path selection from external payload |
| render.yaml/remote health app | cloud deployment/always-on host plan | no mandatory remote engine deployment; retain only optional approved services |

Pure Python validators/parsers/prompts/SQLite/evidence/snapshot contracts are
largely OS-neutral but have NOT passed Windows runtime acceptance. Linux tests
passing do not establish native Windows support. Dependencies/native wheels,
portable bundle, WebView2/resource costs and actual file-lock/process behavior
must be tested later, without starting the installer now.


Current 3.0 model has200Mparameters; PyTorch CPU route exists. Downloaded weights
are noncommercial, NON-PRODUCTION. A final production feature cannot simply
ship/use these weights because a personal benchmark ran; resolve license/use
scope or use an authorized route. Moving to cloud does NOT resolve this gate.
Noncommercial definition excludes production/end-user interactions; commercial
or production use of outputs is also restricted. No commercial/API route is
confirmed available/free here. Never replace3.0with2.5without owner intent.

1CPU/thread,300synthetic points,horizon12,first load/download55.88s;peak process
calls0.59..1.20s;process high-water~2.73GiB, sampled family~2.48GiB. Combined
not a claimed Windows i3 latency or proof of sustainable 8GB total RAM use.

Practical cost to reserve for planning: about3GBprocessRAM observed for
NOT a validated minimum. A4GiBmodel budget is only a planned cap, not OS
enforcement or a guarantee. Actual i3-7100/8GB acceptance remains pending.
on the PC, run new tests, or promise both fit the company PC. Disk/download footprint and
GPU/VRAM requirements were not measured here; no GPU was used or required in
these CPU experiments. No current hardware price or recommended upgrade quoted.

## Acceptance before UI/installer completion

1. No mandatory Codespace references in product runtime/config. Fresh install
   starts local engine/manual controls without remote development host.
2. Sources/Deriv/AI provider outages, disk pressure, stale evidence, model job
   timeout, backup restore and app restart tested on Windows with honest states.
3. Actual resource measurement on authorized PC, within approved ceiling and
   no company-network/folder access; no paid dependencies or secret leakage.
4. All remaining model/source license gates resolved or explicitly unavailable.
5. Only then final UI/installer/manual launch/download and visual acceptance.

No installer, PC software change, model run, provider call or deployment was
performed to record this requirement. Codespace remains development only.
