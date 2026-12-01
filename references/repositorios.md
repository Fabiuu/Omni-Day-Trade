# Repositórios e ferramentas — papel, licença e forma de inclusão

Licenças verificadas via API do GitHub em 2026-11-05. O dono decidiu integrar todos de forma ativa; esta tabela define COMO cada um entra, respeitando "leve, grátis, sem GPU".

| Repositório | Papel no software | Licença (verificada) | Como entra no kit |
| --- | --- | --- | --- |
| Deriv API (developers.deriv.com) | Dados e execução em binárias — **ativa** | Termos da Deriv | Resumida em `references/deriv-api.md`; usada via `websockets` |
| virattt/ai-hedge-fund | Time de agentes com gestor de risco — **adaptado** | MIT | O repo mudou de estrutura (verificado 2026-11-05: virou biblioteca `hedge_fund/` sem os agentes de debate originais). Por isso o kit já traz nossa própria interface de debate (`engine/agents/`) e o repo fica como referência: https://github.com/virattt/ai-hedge-fund |
| TauricResearch/TradingAgents | Agentes em papéis (analista, trader, risco) — **adaptado/referência** | Apache-2.0 | Referência com link: https://github.com/TauricResearch/TradingAgents |
| twopirllc/pandas-ta | Indicadores — **biblioteca ativa** | MIT | Instalado (`requirements.txt`) |
| kernc/backtesting.py | Backtest — **ferramenta separada** | AGPL-3.0 (copyleft) | Dono autorizou cópia/adaptação isolada em 2026-11-05 (LICENSE junto; repo privado; painel pessoal). Só roda à parte em pesquisa local, nunca importado no motor. Link: https://github.com/kernc/backtesting.py |
| polakowo/vectorbt | Pesquisa/backtest avançado — **ferramenta separada** | Licença própria com restrições (NOASSERTION) | Só pesquisa local; confirmar termos antes de adotar |
| freqtrade/freqtrade | Executor/organização — **referência de arquitetura** | GPL-3.0 (copyleft) | Dono autorizou cópia/adaptação isolada e removível em 2026-11-05 (LICENSE junto; repo privado; painel pessoal). Referência: https://github.com/freqtrade/freqtrade |
| AI4Finance-Foundation/FinRL e FinGPT | RL e LLM financeiro — **referência/experimentos futuros** | MIT | Referência com link (FinRL pede GPU: fora do motor) |
| day-trader-skill | Vocabulário e checklists — **referência de conteúdo e inspiração dos novos agentes** | MIT (verificado 2026-11-05) | Referência com link; instalada como skills do Codex; inspira os agentes das tarefas 13/14 |
| tradingview-mcp | Dados do TradingView via MCP — **opcional** (depende de conta) | A confirmar (há vários forks) | Fora da fase 1 |
| Lu-Yi-Hsun/iqoptionapi, cleitonleonel/pyquotex | Clientes não oficiais IQ Option/Quotex — **restrito** | Sem licença clara | Não usar. Se um dia testar: só conta demo, ambiente isolado, fora deste repositório |

## O que está vendored, instalado ou só referenciado

- **Vendored (copiado para `vendored/`):** nada, por ora. A única fonte permissiva que faria sentido copiar (ai-hedge-fund) mudou de estrutura; a interface de debate do kit já cobre o papel. Se no futuro copiarmos algo MIT/Apache, o arquivo LICENSE do projeto de origem vai junto na mesma pasta.
