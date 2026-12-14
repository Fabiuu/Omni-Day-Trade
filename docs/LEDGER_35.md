# Ledger dos 35 itens

Regra: item sem codigo+teste em main, ou sem prova de campo quando
exigida, conta como NAO FEITO. Spec mergeada nao conta sozinha.

## Lista formal (1-19 e 21): 18/20 provados no recorte aceito

- Itens 1, 3-12, 14-19, 21: codigo+teste em main, aceite formal
  registrado. Prova de campo integrada no PC de teste: NAO existe
  (0/20).
- Item 2: NAO FEITO. Falta prova de campo: longa DEMO fechada,
  minimo 30 operacoes unicas, export agregado.
- Item 13: NAO FEITO. Falta prova: segunda maquina limpa completa
  e aceite no PC de teste, p95 residual ate 300 ms.
- DEMO longa com parada segura: NAO FEITO. Falta prova de parada
  segura e remarcacao do dono.

## Nao-motor (22-35)

- 22 FEITO: web/app/RaioXAba.tsx + web/lib/raiox-painel.ts,
  web/tests/raiox-painel.test.mjs, PR #446.
- 23 NAO FEITO: so spec docs/SPEC_ITEM23_RAIOX_CAMPOS.md, PR #448.
  Teste na fila #475, ainda nao em main.
- 24 FEITO: analysis/backtest.py, tests/analysis/test_backtest.py.
  Resultado abaixo do breakeven, sem vantagem provada.
- 25 FEITO: analysis/backtest.py, tests/analysis/test_backtest.py.
  Idem item 24.
- 26 FEITO: analysis/consolidacao_retreino.py,
  tests/analysis/test_consolidacao_retreino.py, PR #399.
- 27 FEITO: web/lib/relatorio-offline.ts,
  web/tests/item27-relatorio.test.mjs, PR #470 squash 0691861.
- 28 FEITO: web/app/v7.css acessibilidade,
  web/tests/item28-acessibilidade.test.mjs, PR #469 squash f00081b.
- 29 NAO FEITO: spec em main; teste na fila #471, ainda nao em
  main. Prova 24/7 no PC: NAO existe.
- 30 NAO FEITO: spec em main PR #454 squash 2a8f8cb; teste na
  fila #480, ainda nao em main.
- 31 NAO FEITO: spec em main; teste na fila #472, ainda nao em
  main. Medicao de RAM/CPU no PC: NAO existe.
- 32 NAO FEITO: spec em main PR #459 squash 3f699ca; teste na
  fila #481, ainda nao em main.
- 33 NAO FEITO: spec em main PR #458 squash 88a904b; teste na
  fila #482, ainda nao em main.
- 34 NAO FEITO: spec em main; teste na fila #473, ainda nao em
  main. Instalador final entregue: NAO.
- 35 FEITO: web/tests/item35-avisos-real.test.mjs, PR #447.

## Contagem verificada

Formal: 18/20 provados, 0/20 campo integrado.
Nao-motor com codigo+teste em main: 22, 24, 25, 26, 27, 28, 35
= 7 de 14. Somando os 18 formais provados: 25/35 verificados.
Os 34/35 anteriores contavam spec como feito; corrigido aqui.
