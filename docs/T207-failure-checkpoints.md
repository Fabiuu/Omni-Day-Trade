# T207: sanitized failure checkpoints for future runs

The previous cloud failure remains undiagnosed. Its old envelope did not retain gateway calls or a failure checkpoint; no reconstruction of the NVIDIA count or cause is claimed.

The durable gateway now records an allowlisted checkpoint at a rejected attempt: transport, response deadline, JSON size, response object, choices/finish reason, message shape, usage, tool reply, completion token bound, or authored-output validation. These labels locate the failed validation, not provider truth or a model-output diagnosis. Authored-output validation can include JSON parsing and schema checks and intentionally does not export their raw text.

The failed-worker envelope also retains only known stage/state labels from the existing durable stage journal. This separates pre-transport adapter failures from failed provider attempts when both ledgers are available. Legacy rows migrate with unknown checkpoint rather than an invented classification.

No provider body, prompt, exception text, token or model report text is exported. No retry, budget increase, model switch, schema repair or fallback is added. This is offline-tested instrumentation, not proof that the original cloud failure has been fixed. All market/export/calibration gates remain closed.
