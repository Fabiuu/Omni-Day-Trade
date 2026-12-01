# T219: exact graph binding in recovered metadata

Bounded Codex review of T218 found that Zep recovery compared the job/deadline but not the graph ID. Reproduced offline by changing the test worker's Zep graph binding. Recovery now requires a separately supplied expected synthetic graph ID and exact equality with zep_jobs.graph. Missing, malformed or mismatched graph yields unverified/null before querying call counts.

The bootstrap obtains that expected ID from the worker result. If the worker result is absent, recovery stays unverified rather than treating the database's own graph claim as independent binding. This intentionally narrows T218: metadata fallback without a worker result is not yet usable until a separately bound pre-worker manifest exists. A result and ledger from one worker are still local receipts, not independent proof of provider state.

17 focused passed; full suite 2420 passed, 1 skipped, 2 existing warnings. No API/provider/cloud call or secret access. Original ValueError and NVIDIA use remain unknown. Outer killed-before-finally recovery, active-machine stop and durable watchdog are still open.
