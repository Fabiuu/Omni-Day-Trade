# Third-party agent knowledge notices

## TradingAgents

Source: https://github.com/TauricResearch/TradingAgents
License: Apache License 2.0, preserved in vendor/TradingAgents/LICENSE.
Methods adapted in engine/agents/knowledge.py from analysts/market_analyst.py, news_analyst.py, sentiment_analyst.py, fundamentals_analyst.py; researchers/bull_researcher.py and bear_researcher.py; risk_mgmt/aggressive_debator.py, conservative_debator.py and neutral_debator.py; managers/research_manager.py and portfolio_manager.py. Debate state machine and round structure adapted in engine/agents/debate_rounds.py from researchers/bull_researcher.py, researchers/bear_researcher.py and managers/research_manager.py. Persistent memory adapted in engine/agents/memory.py from memory/log.py, memory/reflection.py and memory/settlement.py (SQLite instead of markdown, binary win/loss instead of equity alpha, same idempotency and point-in-time discipline).

Changes: translated/condensed methods, removed equity-specific growth/valuation, portfolio sizing and tool execution, retained binary demo JSON contract and current risk constraints. Multi-round debate runs shadow-only with a finite per-candidate LLM call budget and deterministic fallback. No upstream model weights or training dataset adopted: the upstream repository contains prompts, rules and structure, not trained weights. The full vendored license/copyright notices are retained. Preserve any upstream NOTICE when distributing covered material.

## day-trader-skill

Source: https://github.com/Jakeschincariol/day-trader-skill
Pinned upstream revision: 3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd, retrieved 2026-11-06.
License: MIT. Copyright (c) 2026 Jake Schincariol.
Full license: vendor/day-trader-skill/LICENSE.

Eleven SKILL.md documents and README/LICENSE copied as reference under vendor/day-trader-skill. Methods adapted into knowledge.py: chart setup/confirmation, evidence/source discipline, invalidation, bootstrap caveats, risk/budget checks and supervised broker boundary. Stock execution, Congress/SEC specifics and original tool runtime are not product integrations. No code from the skill's broker scripts is executed. Preserve the above copyright and permission notice in copies or substantial portions.

These code/document licenses do not grant licenses to external datasets, websites, model weights or APIs linked from either repository. Installation of skills in a development assistant is separate from the product's runtime prompts. Neither repo provides trained binary-options agents transferable to Nemotron.
