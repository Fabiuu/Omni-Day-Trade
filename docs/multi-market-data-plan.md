# Multi-market data expansion, offline only, 2026-11-07

Only R_100 pilot is authorized now. Do not subscribe to all markets by default.
Retain a per-feed allowlist, quotas and provenance with broker/product/assetclass/
symbol/environment/duration dimensions; synthetic binary weights and training

## Discovery is not universal access

https://developers.deriv.com/docs/data/active-symbols (No auth)
https://developers.deriv.com/comparison/active-symbols/
Use a later approved bounded active_symbols request and parse current fields
underlying_symbol, underlying_symbol_type, underlying_symbol_name, market,
submarket, pip_size. Confirm a symbol/contract exists in this API before enabling.
TheOptionsroute is not a promise of all MT5 stocks/CFDs or every Deriv product.
No public catalogue query was made in this stage. Symbol discovery is a separate
request, not silently included in the single-subscription pilot.

## Rate and scaling

https://developers.deriv.com/docs/limits/
https://developers.deriv.com/docs/best-practices/
Reuse one socket with bounded, paced subscriptions; never assume an unpublished
maximum means unlimited. All other calls220/min14,400/hour reference, mutable.
Track per-feed freshness and subscriptionIDs, deduplicate each symbol/feed and
fan out locally. A global cap and each per-symbol queue must be bounded; otherwise
one noisy symbol can exhaust resources or block every other consumer.

Hypothetical arithmetic, not measured Deriv cadence or storage benchmark:
100 symbols x1tick/second x500bytes =4.32GB/day incoming traffic.
100 symbols x1,440closedcandles/day x200bytes =28.8MB/day,864MB/30days,
before indexes, database overhead, duplicated aggregates or protocol traffic.
One symbol at the same candle assumption is8.64MB/30days. Persisting candles
reduces storage, not incoming tick traffic; a validated candle subscription could
reduce incoming event volume. Derive5m/15m/1h from validated1m candles; mark gaps.

## Free storage choice

Start with bounded localSQLite forR_100. Codespaces is development capacity, not
free24/7hosting: https://docs.github.com/en/billing/managing-billing-for-your-products/managing-billing-for-github-codespaces/about-billing-for-github-codespaces
GitHubFree reference120core-hours/month and15GB-month storage; actual account
remaining quota is not inspected here. Stopping compute does not delete storage.
Do not prolong sessions, attach paid resources or bypass usage restrictions.

SupabaseFree current reference https://supabase.com/pricing :500MBdatabase,
sharedCPU/500MBRAM,5GBuncachedegress plus5GBcachedegress,separate,1GBfilestorage,
2activeprojects,maypauseafter1weekinactivity. Database includes data+indexes,
new project~40-60MB before user tables:
https://supabase.com/docs/guides/platform/database-size
Egress is across services, cycle cumulative:
https://supabase.com/docs/guides/platform/manage-your-usage/egress
Do not mistake1GBfileStorage for extra Postgres database space.

Proposed50%alerts:250MBdatabase,2.5GBuncachedegress,2.5GBcachedegress,
500MBfilestorage, plus50%compute quota if a hosted worker is later chosen.
These are not installed or currently monitored. Need approved project/account
access and current usage before claiming free headroom. No paid plan/card allowed.
At warning, report projected exhaustion and stop expansion. At80%, stop new
backfills; at90%, pause ingestion before provider restriction. Do not delete
history automatically or upgrade. Retention choice and verified compressed
archive must precede deletions. Database vacuum/physical reclaim is not immediate.

## Staged permission gates

1.R_100 finitepilot, then review real schema/bytes/gaps/RSS.
2.R_100 bounded steady-state+history, approved retention and measured host quota.
3.Two or three additional synthetics after explicit selection and permission.
4.Approved public catalogue snapshot, no subscriptions added by discovery.
6.Other asset classes only after API availability, product semantics and costs
are verified and owner approves the specific expansion.

Preserve endpoint/config/protocol across versions. A process restart or installer
update cannot preserve an already-closed socket: reopen under approved durable
operational scope, conservative reconnect limits, no account or trading authority
inferred from permission to receive public data. Current pilot has no reconnect.

Owner direction16:51:PC24h or anothercloud can replaceCodespace for continuous
operation; compare storage choices ifSupabaseFree fills too fast. This directs
architecture research only, not a new subscription, account, installation or
backgroundservice. First choice to investigate is dedicatedproject-localSQLite
for hot recent candles plus daily compressedParquet archives, with an explicit
backup path and retention choice. DuckDB can query sucharchives without loading
all history inRAM; this is a proposal, not a verifiedinstalledcapability or
selecteddependency. Benchmark size and readlatency using current publicfixtures
before promising compressionratios. Do not install on the workPC or open external
ports without its existingprojectscope and needed ownerdecisions. Localstorage
is not a verifiedbackup and a PC beingon does not establish24/7availability.
