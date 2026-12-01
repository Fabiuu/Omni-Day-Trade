# T208: unknown usage remains unknown at the gateway API

A bounded read-only Codex review of T206/T207 reproduced a reporting gap: `WorkerGateway.status()` treated missing token usage as zero. The worker failure envelope already corrected this downstream, but a direct consumer could mistake a partial known subtotal for the total.

The source API now returns:
- `reported_tokens` and `provider_total_tokens`: null while any reserved attempt lacks verified usage.
- `known_reported_tokens`: the explicitly partial known subtotal.
- `token_usage_complete`: false while any usage is missing or invalid.

No attempts is a confirmed zero; a rejected response with valid usage still retains that known usage. Mixed known/unknown calls keep the total null. Legacy missing-usage rows keep total null after migration.

This fixes current offline reporting only. The original cloud usage remains unknown and its `ValueError` cause remains unknown. No new external calls or cloud run were made.
