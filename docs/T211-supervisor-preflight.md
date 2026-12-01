# T211: resource preflight and honest sampling receipts

A bounded Codex read-only review identified missing validation of supervisor resource arguments. Independent offline tests reproduce the control-flow defect: negative, non-integer, non-finite or over-cap inputs reached process creation instead of failing before side effects.

The job supervisor now rejects invalid limits before `Popen`. Lower positive integer limits are supported; the reviewed ceilings remain 3 GiB RSS and 4 GiB allocated storage and cannot be raised through arguments. No process starts on invalid limits.

Receipts now carry explicit RSS/storage sample counts. An instant-exit process can be observed with no samples; its corresponding sampled peaks are null, not a fabricated confirmed zero. Sampled values still are not absolute peak usage or hard container isolation.

Tests use dummy local processes only. No cloud machine, provider call, secret or live order is involved. Existing deadline, descendant cleanup, machine-state and graph-cleanup caveats are unchanged. This does not fix or diagnose the earlier staged cloud ValueError.
