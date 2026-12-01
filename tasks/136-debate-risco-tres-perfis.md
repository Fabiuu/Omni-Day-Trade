# Tarefa 136 — Debate de risco em três perfis (sombra)

## Objetivo

Terceira peça adaptada do TradingAgents: o debate de risco agressivo x
conservador x neutro sobre o candidato, fechado por um juiz (equivalente ao
portfolio_manager), no contrato JSON do motor. Sombra sempre; o RiskManager
determinístico segue como autoridade final.

## Arquivos

- `engine/agents/risk_debate.py` (novo): `run_risk_debate`, `RiskDebateAgent`.
- `engine/agents/team.py`: `build_team(..., risk_debate_rounds=0)` opt-in.
- `engine/agents/knowledge.py`: papel `risk_debate` com fontes.
- `tests/test_136_risk_debate.py` (novo).

## Regras

- Cada perfil vê histórico + último argumento dos outros dois, como DADOS.
- Nenhum perfil propõe stake nem muda limites; só APROVAR/rejeitar a entrada.
- Orçamento finito por candidato (padrão 5 chamadas: 3 perfis + juiz, 1 rodada);
  esgotamento degrada para voto determinístico das falas concluídas.
- Juiz decide pelo mérito, não por ordem de fala; evidência escassa = esperar.

## Testes

`.venv/bin/pytest tests/test_136_risk_debate.py -q`
