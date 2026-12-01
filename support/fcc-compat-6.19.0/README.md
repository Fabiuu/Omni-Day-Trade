# FCC 6.19.0 local compatibility patch

Verified 2026-11-07 on Python 3.14. This is a local package patch, not an upstream release. An FCC upgrade may replace it.

## Scope

- Preserve exact Decimal numeric values when aggregating Chat Completions SSE into JSON. Reject nonfinite numbers.
- For Kilo and Cloudflare only, accept a repeated terminal usage footer if its finish_reason and native_finish_reason exactly match the original ending, it contains usage, and its choice has no new content, reasoning, tool calls, or nonempty logprobs. Other providers and malformed endings remain strict failures.
- No keys, routing defaults, plans, balances, or dependencies changed.

## Preconditions and application

Stop active development sessions before restarting FCC. Locate the installed free_claude_code package using its own Python environment. Keep exact copies of both original files outside this repository. Never back up .env into Git.

Original SHA256 values required before applying compat.patch:

- api/handlers/chat.py: 30d39c3bc9b0df5efd2911b2ee958f56df09f42cf65d97003ce482b65d845502
- core/chat_completions/response.py: 0d02f26f562d2022573422a2962ef5ebecbf3659d6dc4e561109b5567e850f21

If either differs, do not apply blindly. From the package directory, run patch --dry-run -p1 with compat.patch before applying. Restart only FCC after application. Run regression.py using FCC's Python environment. FCC_COMPAT_ROOT can point at a candidate package directory for an offline check.

## Validation

Offline regression reproduces the original Decimal failure, verifies exact numeric precision, rejects float and Decimal NaN/Infinity, accepts the observed repeated Kilo/Cloudflare usage footer (including native_finish_reason=complete), and rejects new content, tools, mismatched reasons, missing usage, system role, other providers, and incomplete streams.

After restart, three sequential requests to the local FCC Chat Completions endpoint returned HTTP 200 and textual OK:

- groq/openai/gpt-oss-20b
- kilo/cohere/north-mini-code:free
- nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b

Requests used only a public test prompt and 256 maximum output tokens. HTTP 200 without nonempty text was not counted as success. This is a connectivity/protocol smoke check, not a coding-quality benchmark or a guarantee of future availability.

## Rollback

Stop FCC and replace the two patched package files with the exact saved originals, verify their SHA256 values above, then restart FCC and check its local health. No project data, keys, or account settings need rollback. Do not delete the backup until the patched service has passed its checks.
