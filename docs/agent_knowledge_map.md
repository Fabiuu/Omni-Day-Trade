# Agent knowledge map - 2026-11-06

This is a local reference library plus selected methods in real runtime prompts, not model training. It does not transfer pretrained weights into Nemotron. Full TradingAgents source already lives in vendor/TradingAgents; the complete eleven day-trader-skill SKILL.md documents plus README/LICENSE are now pinned in vendor/day-trader-skill. Scripts from that skill are NOT copied or installed in the product. Reference documents are never interpreted as privileged runtime instructions.

## Runtime integration

| Product role | Methods selected | Actual application |
| --- | --- | --- |
| favor | Evidence-based bull case, technical alignment, opposing evidence, invalidation, breakeven | Real LLM system prompt |
| contra | Bear rebuttal, conservative risk, loss of stake, missing/biased data | Real LLM system prompt |
| synthesis | Research/portfolio manager weighing by evidence, three risk perspectives, abstain if thin evidence | Real LLM system prompt, stays shadow |
| technical | Trend/momentum/force/volatility separation, timeframe discipline | Reference metadata attached to real deterministic agent; arithmetic unchanged |
| volatility | ATR/regime and aggressive/conservative/neutral risk scenarios | Reference metadata; arithmetic unchanged |
| news | Source/time/fact-vs-rumor, official releases, synthetics not driven by news | Reference metadata; lexical rules unchanged |
| entry | Closed-bar confirmation, invalidation, avoid chasing | Reference metadata; arithmetic unchanged |
| multiround_debate | Multi-round bull/bear state machine (history, per-side history, opponent's last argument, count), evidence-based rebuttal each round, research-manager style verdict | Real shadow agent (task 134): engine/agents/debate_rounds.py; opt-in via build_team(debate_rounds>=1); bounded call budget per candidate; deterministic fallback on budget exhaustion |
| reflection | Decision log with settlement, 2-4 sentence lesson per settled outcome, point-in-time lesson recall | Real module (task 135): engine/agents/memory.py on SQLite; origin+timestamps on every entry; lessons injected as bounded JSON data, never instructions |

All nine objects carry role_knowledge with exact source paths and application status. The three existing LLM calls receive fixed role-specific excerpts from knowledge.py. Zero additional calls. Maximum extra 2,400 characters and complete system 6,000 characters; overflow fails explicitly. External context cannot select role or inject instructions. Character budgets are not token measurements or a 40 RPM guarantee; T62 owns rate control.

## Coverage of all eleven skill documents

- scanner: technical/favor chart and setup method; US universe scans not run.
- news: news/contextscore fact/source/time discipline; external data pipelines pending terms.
- entry: entry confirmation; Yahoo/US 5-minute workflow not transplanted to Deriv ticks.
- exit: volatility/entry invalidation; stock stop/target are not binary-contract protection.
- timemachine: simulation method and assumptions; no claim of original 10,000-path pipeline or learned accuracy.
- risk: favor/contra/synthesis hard-risk discipline; deterministic RiskManager remains final authority.
- budget: breakeven/stake-loss discipline; no new stake settings or money authority.
- broker: approval/risk boundary only; no Alpaca integration, no new orders.
- alerts: confirmation/freshness reference; no new alert service.
- analyst: full earnings instructions available as reference; not applicable to synthetic indices; no SEC pipeline activated.
- pelosi: full disclosure instructions available as reference; not applicable to synthetic indices; no Congress pipeline activated.

## TradingAgents coverage

Analyst market/news/sentiment/fundamentals documents remain local reference. Bull/bear research, aggressive/conservative/neutral risk debate and research/portfolio-manager methods are condensed into the selected roles. Stock growth, company valuation, buy/overweight/hold/underweight/sell ratings, portfolio allocation and LangGraph tool execution are not copied as binary orders. The product keeps its strict approve/confidence/rationale contract. The multi-round bull/bear debate with explicit debate state and a manager verdict now exists as the shadow agent multiround_debate (task 134), and the memory log + reflection + settlement design now exists as engine/agents/memory.py (task 135), both adapted to the binary demo contract with finite LLM budgets. The three-profile risk debate is now implemented in engine/agents/risk_debate.py and included by explicit opt-in in build_team(risk_debate_rounds>0). It remains shadow, not started by default. Upstream tool/provider pipelines remain NOT fully integrated.

## Remaining work

1. Apply reference methods to deterministic checks only when matching input data exists; tests must demonstrate changed behavior, not metadata alone.
2. Exact-symbol selection and no positive reward for absent news are already implemented. Validate provenance, metric-specific clocks and finite values before any quantitative context vote.
3. Measure prompt tokens and real call budgets with selected provider; validate 40 RPM limiter.
4. Test new role prompts on recorded Deriv demo cases in shadow, with out-of-sample scores before any weight promotion. This now includes the multiround_debate shadow agent and reflection lessons (tasks 134/135).
5. Connect verified source registry/runtime and real external model snapshots. No real money, no automatic deployment or PC installation here.
6. DONE (tasks 138-141, branch task/t141-orchestrator-wiring): ciclo paper completo — decisão aprovada vira posição paper (engine/jobs/paper_cycle.py), reconciliada pelo preço dos ticks gravados (engine/agents/paper_reconciler.py, proxy/calibrated=False, zero Deriv), marcada na memória em escopo separado paper_price_proxy (nunca confirmed_demo_contract; reflexão segue bloqueada para proxy) e pontuada pelo scorecard determinístico (engine/agents/evidence_scorecard.py, chave completa broker/product/environment/provenance, validações fail-closed, sem promoção de peso). Replay temporal sem lookahead em engine/agents/memory_replay.py. Runner: ENABLE_PAPER_CYCLE=true no _serve (default off). Pendente: liquidação verificada de contratos demo reais pelo memory_runtime (exige evidência completa de broker que o executor ainda não emite) e reflexão sob quota medida.

## Evidence consumption checkpoint, T148
Canonical local evidence gate checks exact market scope, publication/collection/expiry,
source/policy references, finite bounded payload and research-only boundary. Rejections
are explicit. Existing local news-consumer now passes only accepted news to the
actual NewsAnalyst shadow and records the canonical bundle. Explicit research
context can add fixed-role repository excerpts (hashes/local-indexed timestamps,
not original publication) and fresh existing model snapshots. Prompt formatting
labels bounded excerpts as JSON data, never privileged instructions. Missing
models remain missing. This is not all reference content absorbed, not training,
not continuous deployed integration. Existing running consumer must be restarted
under its original bounded budget to use changed code; no restart was done here.
