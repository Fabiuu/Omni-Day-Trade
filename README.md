<p align="center">
  <img src="docs/vitrine/assets/omni-icon-rounded.png" width="200" alt="Omni Day Trade">
</p>

<h1 align="center">Omni Day Trade</h1>

<p align="center"><strong>Eleven AIs vote. Risk decides. You're in command.</strong></p>

<p align="center">Omni Day Trade is a team of AI agents that debates every trade for and against — with a risk manager above them all, holding a veto no AI can override.</p>

<p align="center">🤖 A team of AIs that disagrees on purpose: no trade passes without surviving the debate<br>
📡 Live market, news and sentiment data, 24/5<br>
🛡️ Hard risk rules — no martingale, ever; REAL only with one click from you<br>
🖥️ Full panel on PC and mobile<br>
🔓 Free and open source</p>

<p align="center">
  <b><a href="https://github.com/Fabiuu/Omni-Day-Trade/releases/tag/v1.0.0-beta.1">Download v1.0.0-beta.1</a></b> ·
  <a href="#-how-it-works-end-to-end"><b>See how it works</b></a>
</p>

<p align="center">
  <a href="https://github.com/Fabiuu/Omni-Day-Trade/releases/tag/v1.0.0-beta.1"><img src="https://img.shields.io/badge/release-v1.0.0--beta.1-35d0ff" alt="release v1.0.0-beta.1"></a>
  <a href="docs/tutoriais/02-install.md"><img src="https://img.shields.io/badge/platform-Windows-2dffa8" alt="Windows"></a>
  <a href="#%EF%B8%8F-legal-notice"><img src="https://img.shields.io/badge/mode-DEMO%20%2B%20REAL-ffd166" alt="DEMO + REAL"></a>
  <a href="#%EF%B8%8F-legal-notice"><img src="https://img.shields.io/badge/license-personal%20%2B%20non--commercial-8fa6a0" alt="license"></a>
  <a href="https://omni-day-trade.vercel.app"><img src="https://img.shields.io/badge/website-omni--day--trade.vercel.app-2dffa8" alt="Website"></a>
</p>

<p align="center">
  <a href="https://github.com/Fabiuu/Omni-Day-Trade/releases">Releases</a> ·
  <a href="#-each-module-in-detail">Features</a> ·
  <a href="docs/tutoriais/02-install.md">Requirements</a> ·
  <a href="docs/tutoriais/02-install.md">Install</a> ·
  <a href="#-tutorials">Tutorials</a> ·
  <a href="#-open-source-credits">Credits</a>
</p>

<p align="center"><img src="docs/vitrine/assets/omnidt-hero-video.gif" alt="Omni Day Trade"></p>

---

## 🌌 What is this

**Omni Day Trade** is a Forex binary-options robot (M15) where **no machine decides alone**. Every potential entry crosses a relentless funnel: live data, numeric filters, time and calendar gates, a **debate of agents voting for and against**, and a **risk manager with absolute veto power**. If any guardian says no, nothing happens.

It's not a "signal bot". It's an architecture of distrust: the system was built to stop itself from trading — and only trades when the evidence outweighs the caution.

---

## 🌀 How it works, end to end

```
LIVE TICKS ──▶ NUMERIC FILTER ──▶ GATES ──▶ AGENT DEBATE ──▶ WEIGHTED SYNTHESIS ──▶ RISK (veto) ──▶ DEMO EXECUTION ──▶ JOURNAL THAT TEACHES
```

1. **Collection** — Deriv ticks and candles, 24/5, pair by pair, with the health of every source monitored.
2. **Numeric filter** — pure statistics per pair and per hour: no measured historical edge, not even a candidate.
3. **Gates** — allowed time windows, high-impact news lockout, volatility guards.
4. **Debate** — specialist agents vote CALL, PUT or ABSTAIN, in rounds, with a real accuracy score weighting every vote.
5. **Synthesis** — a synthesis agent consolidates the debate into a single auditable verdict.
6. **Risk** — hard limits, loss-streak pause, per-edge trade cap. **No martingale. Ever.** Risk has the final veto.
7. **DEMO execution** — real broker payout quote at entry time; every trade recorded.
8. **Journal** — every decision, vote, reason and outcome becomes memory. The system studies its own mistakes.

![The funnel](docs/vitrine/assets/omnidt-funil.gif)

---

## 🤖 The agent team

Eleven agents. Each with a role, a score and the right to abstain. The accuracy score is measured on real demo trades — an agent that misses loses weight; a new agent joins as a **shadow** and only votes for real after **≥100 comparable trades with a +2pp edge** (a measured system rule).

| Agent | Role |
| --- | --- |
| 🔥 **Hikari** | Bull vote (CALL) |
| ⚡ **Kairo** | Technical analyst |
| 🛡️ **Raiden** | Volatility filter |
| ⏱️ **Tokei** | Entry-timing gate |
| 🌋 **Fogueira** | Debate synthesis |
| 📰 **Fumi** | News analyst |
| 🕰️ **Azathoth** | Time Machine — Monte Carlo over long history |
| 🌍 **Atlas** | Aggregate context (adjustment, not a vote) |
| 🌑 **Yami** | Bear vote (PUT) |
| 🌸 **Hibana** | Round-based debate |
| 🛡️ **Mamoru** | Round-based defense |

![The team](docs/vitrine/assets/omnidt-debate-v2.jpg)

![Agents in action](docs/vitrine/assets/omnidt-agentes-video.gif)

---

## 🧱 Each module, in detail

| Module | What it does |
| --- | --- |
| **Tick collector** | 24/5 Deriv stream with reconnect, retention and health checks |
| **History & candles** | Paginated backfill, M1/M5/M15 candles, local cache |
| **Indicators** | Technical layer computed over real candles |
| **Filters & gates** | Numeric filter per pair/hour, time windows, news lockout |
| **Realistic backtest** | Latency, slippage, random baseline and **untouched holdout** — no self-deception |
| **Memory & journal** | Auditable SQLite: every decision, vote and outcome; memory consolidation |
| **DEMO executor** | Buys on the demo account with real payout quotes; displayed breakeven = 1/payout |
| **Orchestrator + watchdog** | M15 edge cycles, supervision, automatic restart, auditable HALT |
| **PWA panel** | Web interface (Next.js) with votes, score, curve and engine errors — mobile-first in the new version |
| **WhatsApp alerts** | Daily digest, accuracy drops and critical events |
| **Encrypted backup** | Protected engine state, with rotation |
| **Guard suite** | **1475 tests passing** (measured in the suite), including byte-for-byte golden tests and the anti-synthetics guard |

---

## 🛰️ Data sources

| Source | What for |
| --- | --- |
| **Deriv** | Ticks, candles, demo execution and real-time payout quotes |
| **Economic calendar** | Entry lockout near high-impact news |
| **FRED (St. Louis Fed)** | Macro series, including VIX |
| **BLS + Eurostat** | Official macro indicators (context, fail-closed) |
| **GDELT + RSS** | News and sentiment for Fumi |
| **Stooq / Fear & Greed** | Index context and risk appetite |

Everything with a source of truth, its own cache and an explicit failure mode: if a source goes down, the system **doesn't invent data** — the field stays "waiting".

---

## ⛔ The rules no one breaks

- **No martingale. EVER.** Proven in the suite: any path that doubles the stake after a loss is refused by design.
- **Emergency STOP always available** — one STOP EVERYTHING button, no second question.
- **Shadow by default**: every decision change starts measured in parallel, without trading.
- **Synthetics forbidden**: only the 25 pairs of the Forex universe; any other instrument is refused by test.
- **Hard limits**: per-edge trade cap, one per pair, automatic pause on loss streaks.
- **REAL only with the owner's explicit action** — no automation turns on real money by itself.

![Risk shield](docs/vitrine/assets/omnidt-shield-v2.jpg)

---

## 🧪 Proof before money

This repository's public commitment is honesty:

- **No edge result exists yet.** Period. When one exists, it will be measured on demo, with a comparable number and a confidence interval.
- Promoting any rule: **≥100 comparable trades and +2pp of edge**, decided manually.
- Backtest with latency, slippage and a **random robot as baseline**: if the strategy can't beat chance, it's worth nothing.
- **Untouched holdout**: the final validation data never takes part in any tuning.

---

## 🗺️ Roadmap in steps

1. ✅ **Read-only** — collection, statistics and journal
2. ✅ **Demo with panel** — debate, demo execution, cloud↔PC relay
3. 🔄 **New interface** — mobile-first panel (preview below)
4. ⏳ **Assisted autonomy** — signed requests with a 2nd factor per action
5. 🔒 **REAL** — only with accumulated proof and the owner's explicit click

![Roadmap](docs/vitrine/assets/omnidt-roadmap-v2.jpg)

---

## 🖥️ New interface (preview)

The next generation of the panel: Liquid Glass across the whole screen, identical horizontal layout on PC and mobile, real data or "waiting" — never placeholder.

![New interface](docs/design/referencia-front-novo-FINAL-20261130.jpg)

*Illustrative mockup — fictional numbers.*



---

## 📚 Tutorials

Complete step-by-step guides in the [`docs/tutoriais/`](docs/tutoriais/) folder:

1. [Download the project](docs/tutoriais/01-download.md)
2. [Install on Windows](docs/tutoriais/02-install.md)
3. [Set up Deriv DEMO access](docs/tutoriais/03-deriv-demo.md)
4. [First run](docs/tutoriais/04-first-run.md)
5. [Every panel tab](docs/tutoriais/05-panel.md)
6. [WhatsApp alerts](docs/tutoriais/06-whatsapp-alerts.md) (coming soon)
7. [Uninstall / run without installing](docs/tutoriais/07-uninstall.md)

---

## 🧬 Open-source credits

This project stands on the shoulders of giants: Deriv API, pandas-ta, TimesFM/Chronos, FinRL, FinGPT, ai-hedge-fund and TradingAgents. The `vendor/` content is third-party upstream, under their own licenses.

Videos: Pixabay (landing hero background + top GIF, agents section and closing "your money, your rules" video). Details and license links in [docs/media-credits.md](docs/media-credits.md).

---

## ⚖️ Legal notice

Omni Day Trade is a **personal, experimental and non-commercial project** — nothing is for sale here. Start on DEMO and go REAL whenever you want: REAL only turns on with your explicit action. Trading involves risk of loss, this is not investment advice and there is no promise of results.

## 📦 About this repository

Source code, documentation and releases of Omni Day Trade. Releases (Windows installer) on the **Releases** tab of this repository.

---

## 💵 Your money, your rules

The money is yours and so are the rules: hard limits, an emergency STOP always at hand, and REAL only with your explicit action — no automation touches real money on its own.

> ⚠️ Trading involves risk of loss. This is not investment advice. No promise of results.

![Your money, your rules](docs/vitrine/assets/omnidt-risco-video.gif)

---

<p align="center"><b>Demo first. Proof always.</b></p>

![Closing](docs/vitrine/assets/omnidt-closing-v2.jpg)

## Documentacao DEMO

- Guia de uso do painel: `docs/GUIA_USO_PAINEL.md`
- Guia do usuario DEMO: `docs/GUIA_USUARIO_DEMO.md`
- Notas da versao DEMO: `docs/CHANGELOG_DEMO.md`
- Mapa de modulos: `docs/MAPA_MODULOS.md`
