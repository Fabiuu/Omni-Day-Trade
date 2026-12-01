# Tarefa 10 — Orquestrador: o ciclo de 5 a 10 minutos

## Objetivo

Ligar todas as camadas no ciclo de operação aprovado, nos três modos (observar, sugerir, autônomo na demo).

## Arquivos que você pode criar/alterar

- `engine/orchestrator.py` (implementar)
- `tests/test_10_orquestrador.py` (criar)

## Implementação exata

`Orchestrator.run_cycle()` executa, em ordem:

1. Lê candles recentes de cada símbolo (banco) e calcula `SignalSet` (indicadores + regime).
2. Aplica `passes_gates` com payout atual (proposal sem compra, ou cache) e blackout (`EconomicCalendar`).
3. Nos candidatos que passam: coleta votos dos agentes ativos (sombra registra, não conta).
4. Pondera votos pelos pesos do `Scoreboard` no regime atual: aprovado se soma(peso * confiança dos a favor) > soma(dos contra) E acerto histórico do conjunto > ponto de equilíbrio + margem.
5. `RiskManager.check`; veto registrado no journal com motivos.
6. Modo `OBSERVE`: só registra o que faria. `SUGGEST`: grava a proposta para o painel (tabela `decisions` com `approved=1` e status de espera). `AUTONOMOUS_DEMO`: chama o `Executor`.
7. Resultados atualizam placares e journal.

Fallback de cota: em `QuotaExceeded`, o ciclo continua **só numérico** (sem votos) e marca o estado no journal.

Testes: ciclo completo em modo OBSERVE com camadas falsas grava signal, votes e decision no banco; cota estourada → modo só numérico.

## Critério de pronto

1. `.venv/bin/pytest tests/test_10_orquestrador.py -q` passa. 2. `.venv/bin/pytest -q` limpo. 3. `PROGRESS.md` atualizado.
