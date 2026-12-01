# T223: supervisor exception keeps cleanup unknown

Bounded Codex review found the outer supervisor call could raise before constructing a final result, leaving no receipt. Reproduced with dummy OSError, RuntimeError and KeyboardInterrupt. The generated outer now catches this failed boundary, writes a sanitized outer_supervisor_exception_unverified envelope, and clears local key references in finally.

The exception text is never exported. Tracked cleanup is false/unverified, no audit recovery is attempted on that path, and machine/order/calibration/export flags remain false. This is an incomplete-work receipt, not a successful shutdown or permission to replay. No attempt is retried.

13 focused passed; full suite 2441 passed, 1 skipped, 2 existing warnings. Tests execute actual generated outer code with a dummy raising supervisor. No cloud/provider/secret action occurred.

The same conservative exception envelope also covers other failures inside the outer processing boundary; its label identifies that boundary, not a proven subprocess root cause. A failure to write RESULT or a killed outer still cannot guarantee delivery. Active-machine stop/watchdog and original cloud ValueError remain unresolved.
