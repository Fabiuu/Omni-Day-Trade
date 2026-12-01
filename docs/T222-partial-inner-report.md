# T222: keep outer receipt when inner JSON is incomplete

The generated outer code previously parsed inner-result.json without a recovery boundary. A process killed during write could leave partial JSON and make the outer fail before saving its supervisor receipt or sanitized audit projection.

It now treats absent, malformed, non-object, oversized (>100 KB), unreadable or symlinked inner reports as incomplete/unverified. The outer still records its own supervisor result and, only after tracked cleanup confirmation, attempts the fixed-root metadata recovery. Rejected file content and exception details are not reflected in the artifact. A valid object report remains the trusted-local bootstrap format; this is not a generic external report importer.

Six new tests execute actual generated outer code with partial JSON, list/null/string roots, oversized input and a symlink target. They confirm an incomplete artifact is still saved, private test strings are absent, and machine verification remains false. Full suite 2438 passed, 1 skipped, 2 existing warnings.

No provider/cloud/secret action occurred. This does not protect a killed outer process or lost filesystem, validate active-machine stop, or diagnose the original cloud failure. No new run is authorized.
