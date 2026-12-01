# T220: pre-worker local manifest for missing-result recovery

The worker now writes an exclusive, private, fsynced identity manifest before opening a gateway or provider transport. It binds job, graph, deadline, synthetic scope and exact fixture digest. A separate strict reader requires those expected values and rejects missing/corrupt/symlinked/oversized or mismatched receipts.

The inner bootstrap recovery uses this pre-worker manifest instead of a possibly missing worker-result file to bind the SQLite projection. Offline test deletes worker-result after a dummy worker run and still recovers the matching metadata; other tests prove the manifest exists before gateway construction, cannot be overwritten, and rejects changed scope/digest/graph/deadline/job.

This manifest and SQLite remain local receipts produced by the same worker process. Separate storage and creation ordering reduce accidental mismatch or missing-result ambiguity; they are not cryptographic, adversarially independent or proof of external provider state. No secret or model data is stored. Failed binding means unverified/null, not inferred zero. The manifest does not authorize cleanup, replay or compute.

Full suite 2428 passed, 1 skipped, 2 existing warnings. No API/provider/cloud call or token access. Outer killed-before-finally recovery is still open because the outer bootstrap has not yet been wired to a deterministic inner run root. Active-machine shutdown/watchdog and original cloud ValueError remain unresolved.
