# Agent evidence contract v1

Local, bounded, research-only. No fetch, model call, order, secret or authority
is granted by a record. A policy_ref is an audit reference, never permission.

Fields: kind(news/macro/metric/document/model/candles), source, source_ref,
policy_ref, symbol, asset_class, observed_at, fetched_at, valid_until, payload,
research_only=true. UTC clocks are integers; observed <= fetched <= now;
expiry must be in the future and within the kind's maximum TTL. Payload is a
finite bounded JSON object; actual metric adapters must additionally verify
units/event-specific clocks. Generic contract does not prove semantic accuracy.

No cross-market fallback. Synthetic indexes reject real-world news/macro/metric
causality. Source refs support https/repo/sha256, no credential/query-bearing
URLs. Invalid data yields an explicit rejection reason, never a fake zero.
Rows receive deterministic digests and an untrusted-data label. Digests do not
authenticate authorship. Caller-owned nested data is copied; duplicates removed.

`assemble_evidence` always complete=false: valid rows alone do not prove the
whole ecosystem integrated. Batches <=100; individual payload <=8KB. Expiry is
based on the observed event, not normalization time. Static project documents
use local_indexed_at explicitly, never pretend original publication timestamps.

Actual local NewsAnalyst consumer now gates news via this contract before the
vote. It retains the accepted bundle and rejection trail in source-context output.
The pre-existing consumer process still runs its original loaded code until a
separately coordinated bounded restart; no restart or new loop is done here.

Explicit build_research_evidence reads at most3 fixed-role reference files,
only paths already in role knowledge, no path traversal/symlink escape. It
preserves content hashes and bounded1200-character excerpts. It can read existing
strict snapshots without running models, exposing missing/stale states. Model
records still require actual model/card/license and input validation upstream.

The user prompt can format six accepted records as bounded JSON data. It does
not put retrieved documents in the privileged system role. A short excerpt is
not all of TradingAgents/day-trader-skill copied into every agent. The supported
methods remain the selected fixed prompts plus implemented debate/risk/memory.

Pending: metric-specific event/collection/period provenance, semantic Portuguese
news scoring, verified long-history import, fresh real model outputs and measured
sustainable scheduling, end-to-end deployed consumption. No fabricated P&L or
calibration, no model training or live execution implied.
