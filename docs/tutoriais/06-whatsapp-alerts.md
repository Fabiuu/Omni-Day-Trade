# Tutorial 6 — WhatsApp alerts (coming soon)

> **Coming soon:** real sending and the consent flow are still being wired. This page describes the design; the setup steps will be updated when it ships.

Omni Day Trade will talk to you on WhatsApp — you won't need to keep watching the panel.

## What arrives

- **Daily digest**: how the day went (accuracy, signals, learning).
- **Accuracy drop**: when consensus starts underperforming expectations.
- **Critical events**: feed failure, stopped engine, triggered gate.

## How it works

The engine talks to WhatsApp through a controlled relay. Messages go **only to your number** — the channel is alert-only and accepts no chat commands.

## Channel security

- No token, IP or account data ever appears in messages.
- The relay uses its own secret (HMAC) and rejects forged calls.

Next: [Tutorial 7 — Uninstall](07-uninstall.md).
