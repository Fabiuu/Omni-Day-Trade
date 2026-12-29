# Ledger dos 35 itens

Regra: item sem codigo+teste em main, ou sem prova de campo quando
exigida, conta como NAO FEITO. Spec mergeada nao conta sozinha.

## Lista formal (1-19 e 21): 20/20 provados no recorte aceito

- Itens 1, 3-12, 14-19, 21: codigo+teste em main, aceite formal
  registrado. Prova de campo integrada no PC de teste: NAO existe
  (0/20).
- Item 2: FEITO (campo, PC de teste). Copia destacada autorizada
  pelo dono incluindo WAL, com zero escritor do runner, hashes dos
  originais (banco+WAL+SHM) iguais antes/depois e consolidacao do
  WAL somente na copia. Gerador offline publicou o par
  backup+manifesto (verified=sqlite_integrity_ok+sha256,
  sha256_par conferido); export analysis/medicao.py sobre a copia
  expandida (integrity ok, mode=ro): 30 operacoes liquidadas
  (13W/17L, P/L DEMO -US$ 6,44, ignoradas 0), recortes por par,
  hora UTC e direcao somando 30 cada; por agente vazio com
  sem_agente=30 (a longa nao gravou votos). Checkpoints A/B de
  aquisicao reconciliados e encadeados por hash (antes/depois);
  nao sao checkpoints do orquestrador da longa, que nao existiam
  neste ensaio. Manifesto de export com hashes e contagens
  gravado no PC de teste; banco/copia nao publicados.
- Item 13: FEITO. Aceite no PC de teste registrado e prova em
  Windows limpo descartavel (runner windows-latest autorizado)
  na PR #542, squash ae8f75a, run 50174367974: instalacao em
  pasta padrao e nao-padrao com PATH minimo, painel sem
  credencial respondendo, desinstalacao sem residuo e sonda
  p95 residual normal 65,22 ms e inversa 65,67 ms (limite
  300 ms; 40 amostras e 40 aquecimentos por serie). JUnit
  oficial da PR: 14.668 casos, B=0, 8 skips, LOST=0.
- DEMO longa com parada segura: FEITO. 30 operacoes unicas
  liquidadas em DEMO (13W/17L, P/L DEMO -US$ 6,44, stake US$ 1),
  export agregado sem identificadores, parada segura provada no
  PC de teste: pausa ativa bloqueou ordens novas em duas bordas
  consecutivas (gate pausa_normal, approved=false), 0 ordens
  enviadas durante a pausa, 0 pendentes.

## Nao-motor (22-35)

- 22 FEITO: web/app/RaioXAba.tsx + web/lib/raiox-painel.ts,
  web/tests/raiox-painel.test.mjs, PR #446.
- 23 FEITO (codigo+teste): PR #475 squash de65d6e.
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
- 29 FEITO (codigo+teste): PR #471 squash e0bf0b7. Prova 24/7
  no PC: NAO existe.
- 30 FEITO (codigo+teste): PR #480 squash 31e8251.
- 31 FEITO (codigo+teste): PR #472 squash c663ab5. Medicao de
  RAM/CPU no PC: NAO existe.
- 32 FEITO (codigo+teste): PR #481 squash bc94835.
- 33 FEITO (codigo+teste): PR #482 squash 377bdcc.
- 34 FEITO (codigo+teste): PR #473 squash 34c9199. Instalador
  provado em Windows limpo descartavel na PR #542; release
  publica final segue etapa separada.
- 35 FEITO: web/tests/item35-avisos-real.test.mjs, PR #447.

## Contagem verificada

Formal: 20/20 provados no recorte aceito, 0/20 campo integrado.
Nao-motor com codigo+teste em main: 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35
= 14 de 14. Somando os 20 formais provados e a DEMO longa: 35/35 verificados.

## Aceite de campo: 33/35

Contagem de campo aceita pelo dono: 33/35, abertos somente os
itens 5 e 29, ambos com janela de prova em curso na v1.3.1.

- Bug 9 (agentes/consenso painel x backend): ACEITO. Tres
  leituras no PC de teste com painel igual ao backend no mesmo
  segundo (2/5, 2/5 e 3/5), numerador nao trivial.
- Item 31 (painel RAM/CPU/carga): ACEITO COM CONDICAO. Janela
  limpa de 120 amostras: RAM media 18,23 MB e pico 70,99 MB
  (limite 300 MB), CPU media 0,0015% e pico 0,026% (limite
  2%), carga principal mediana 0,798 s (limite 2 s). Ressalva:
  RAM/CPU e carga medidos em builds diferentes. Condicao:
  reconfirmar RAM/CPU/carga do painel na v1.3.1 usando somente
  as amostras da janela do item 29, sem sonda extra; se
  reprovar, o item 31 volta a aberto e a contagem cai de
  33/35.

## Correcao de contagem: 32/35 oficiais

Leitura da janela do item 29: duracao, bordas, saude e reconexao
passaram, mas o amostrador nao gravava RAM/CPU, e RAM sem
vazamento sustentado e criterio do item. Item 29 NAO fechado sem
RAM; item 31 segue pendente de reconfirmacao com RAM/CPU/carga
medidos. Contagem oficial ate provar: 32/35 confirmados, fora
itens 5 (janela em curso), 29 (RAM nao medido) e 31 (pendente).
O amostrador passa a gravar ram_mb/cpu_s/cpu_pct por processo e
carga_ms, com resumo por papel, para a janela nova fechar 29 e
31 juntos.
