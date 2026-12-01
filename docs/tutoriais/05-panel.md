# Tutorial 5 — The panel, tab by tab

The local panel (`http://127.0.0.1:3100`) is **read-only**: it shows everything the engine does, but accepts no commands. It exposes no IP, token or state to the network.

## The tabs

| Tab | What it shows |
|-----|---------------|
| **Feed** | Live EURUSD ticks, straight from Deriv |
| **Debate** | The 11 agents voting in real time: CALL / PUT / ABST, with conviction |
| **Audit** | Record of decisions and the reasoning chain |
| **Shadow** | Results from the parallel simulator (what the engine would do without executing) |
| **Evolution** | Accuracy metrics and consensus evolution |
| **Postmortem** | Autopsy of closed trades: why it won or lost |

## Public panel (DEMO mode)

The cloud-hosted panel shows the **same readings**, with extra security:

- `robots.txt` + `X-Robots-Tag` **noindex** headers on every route — invisible to search engines;
- **rate limit** of 5 login attempts per 10 minutes per IP;
- **zero personal data** in code and bundle (proven by automated scans);
- no source maps in production.

## Mobile

The panel's new version is **mobile-first**: the phone gets the same horizontal layout as the PC, with real data or "waiting" — never placeholder.

Next: [Tutorial 6 — WhatsApp alerts](06-whatsapp-alerts.md).
