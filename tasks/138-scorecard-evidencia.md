# Tarefa 138 — Scorecard de evidência por agente (determinístico)

**Origem:** adaptado de `vendor/ai-hedge-fund` (licença MIT), módulos
`hedge_fund/scorecard` e `hedge_fund/fund/spec.py` (AllocationPolicy).
Uso privado, sem redistribuição; aviso de atribuição mantido aqui.

## O que é
Pontuação estatística por produto (agente × ativo × direção × prazo), sem IA:
n, taxa de acerto, retorno médio, t-stat (média / (desvio/√n)), drawdown e
multiplicador sugerido `clip(1 + 0.25·t, 0.25, 2.0)`. Abaixo de 20 evidências
(min_evidence) o peso fica intacto (regra "shrunk to the mandate"); o piso de
0.25 mantém o agente cortado produzindo para poder recuperar peso.

## Regras aplicadas do feedback de revisão (isolamento temporal e por produto)
- **Por produto:** chave (agent, symbol, direction, duration_s) — nunca mistura
  ativos, direções ou prazos na mesma série.
- **Corte temporal duplo (as_of):** uma decisão só entra se o RESULTADO foi
  observado até o corte E o REGISTRO foi gerado até o corte — bloqueia
  lookahead e backfill tardio em backtest.
- Só votos a favor contam na série (voto contra não tem entrada de capital);
  outcome void é ignorado.
- Multiplicador é diagnóstico sombra: promoção de peso real continua exigindo
  acurácia medida fora da amostra (regra do projeto).

## Entregas
- `engine/agents/evidence_scorecard.py` — núcleo determinístico.
- `scripts/run_evidence_scorecard.py` — CLI: lê a memória (tarefa 135) e
  imprime a tabela por produto. Diagnóstico; não move peso ativo.
- `tests/test_138_evidence_scorecard.py` — 9 testes (matemática, isolamento,
  corte temporal duplo, rejeição de void/voto contra, CLI ponta a ponta).

## Pendências (próximas tarefas)
- Memória não registra `duration_s`: scorecard usa 0 até o wiring do
  orquestrador gravar a duração real por decisão.
- Suíte completa no Codespace (Python 3.12 + pandas-ta): validação global
  segue pendente como nas branches anteriores.
