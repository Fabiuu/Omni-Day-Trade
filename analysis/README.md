# Analise offline

## Replay de decisoes rotuladas (issue 63)

Replay offline e deterministico das decisoes gravadas ja liquidadas
(rotulo conhecido), com relatorio de acerto vs breakeven por total,
direcao e par. Sem rede, sem ordem, journal somente-leitura.

```bash
python3 analysis/replay_decisoes.py --journal <db> --saida ./replay-relatorio
```

## Medicao por par, hora, direcao e agente (item 2)

Relatorio offline com os 4 cortes, lendo o banco do motor (so
leitura). Nunca escreve no banco, nunca toca no motor.

```bash
python3 analysis/medicao.py --db <caminho-do-banco> --saida ./medicao-relatorio
```

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 =
ok, 1 = erro de banco, 2 = argumentos invalidos.

Fontes: journal kind='result' (evidencia canonica do settlement,
ligada por contract_id a orders -> decisions -> signals) + votes
(approve=1) para o corte por agente + paper_positions resolvidas
(origem 'paper', sem atribuicao por agente). Deterministico: mesma
entrada => mesma saida (chaves ordenadas, sem relogio no relatorio).

## Harness da prova do item 29 (24/7)

Mede a prova do modo continuo 24/7 (decisao registrada 06/12: janela
>= 2x o intervalo usual de reinicio voluntario E atravessando 00:00
UTC). O 24/7 em si e da Instinct; este harness so MEDE e reporta.
Nunca edita o motor, nunca toca em ordem, stake ou sentinela.

## Criterios (todos precisam passar)

| Criterio | Regra |
|---|---|
| mesmo_pid | O PID do LAUNCHER e o mesmo do inicio ao fim; nenhum evento do jsonl com outro pid; sem divergencia de runner_commit. |
| zero_bordas_perdidas | Toda borda M15 em (inicio, fim] tem episodio terminal (settled ou no_signal_documented). Mercado fechado e bloqueio por manual_review nao sao perda (sao contados a parte). |
| ram_plana | Inclinacao do RSS do launcher <= 5 MB/h apos 2 h de aquecimento; idem para o WS max por episodio do runner (se houver dados). |
| reconexao | >= 1 linha `reconectado` no token-probe.jsonl dentro da janela (o socket caiu e foi reconectado + reautenticado). |
| cruzou_00utc | Ha uma virada 00:00 UTC dentro de [inicio, fim], ou o inicio esta ate 15 min apos uma virada (a prova comecou NA virada). |

Gates duros (FAIL direto): halt do sistema, runner_commit divergente,
launcher morto no meio, nenhum episodio na janela.

## Fontes (todas leitura, todas ja existiam)

- `launcher-continuo.jsonl` (eventos: runner_commit_episodio,
  saida_rc_contagem, halt, stop, crash).
- `episodios/ep-<borda>-a<n>.stdout.txt` (status final = ultima linha
  JSON com `status`) e `.stderr.txt` (linhas `market_probe` e
  `mercado_fechado_decisao` — nunca no stdout).
- `token-probe.jsonl` (`reconectado` = reconexao do websocket).
- `runner-ram-metrics.csv` (WS do runner por episodio).
- `launcher-continuo-estado.json` (ultimo_terminal).
- `/proc/<pid>/status` (RSS do launcher, amostrado pelo harness).

## Como rodar (Cloud Shell, DEMO, depois das 21h)

Rode dentro de um tmux (a prova dura horas). O checkout do runner e
a main atual; o commit e o HEAD da main no momento do run.

```bash
# 1) no checkout do repo, na main atualizada:
git checkout main && git pull --ff-only origin main
COMMIT=$(git rev-parse HEAD)   # 40 hex; o harness valida o formato

# 2) rode o harness (o --pin vem do cofre do operador; nunca em arquivo):
python3 analysis/prova29_harness.py \
  --runner-root "$PWD" \
  --runner-commit "$COMMIT" \
  --work-root "$WORK_ROOT" \
  --db-path "$DB_PATH" \
  --pin "$PIN" \
  --duracao-min 420 \
  --saida ./prova29-20261206
```

`$WORK_ROOT`, `$DB_PATH` e `$PIN` sao os mesmos que o operador ja usa
para rodar o launcher direto; `--service`/`--username` e os de LLM
tem os mesmos defaults do launcher (passe-os se o seu setup usa
outros). `--max-minutes` default 30 (por episodio, como no launcher).

**Horario de inicio:** para o criterio `cruzou_00utc` passar, comece
a prova as 21:00 BRT em ponto (ou ate 15 min antes, com o mercado
ainda fechado — o runner reporta `market_closed` ate a reabertura).
Comecando depois das 21:15 BRT, a proxima virada 00:00 UTC so vem
24 h depois e o criterio falha; nesse caso estenda a janela.

**Parada:** no fim da janela o harness para o launcher pelo PARAR
TUDO (POST no stop server, porta 8137 por padrao) — saida limpa
entre episodios, com o episodio em curso terminando antes. Se o stop
server nao responder, usa SIGTERM e, em ultimo caso, SIGKILL (o
metodo fica registrado no relatorio).

## Se o Cloud Shell reiniciar no meio

O launcher segue rodando (orfo). Retome o acompanhamento com:

```bash
python3 analysis/prova29_harness.py --anexar --saida ./prova29-20261206
```

O estado (inicio, pid do launcher, amostras de RAM) esta em
`./prova29-20261206/estado.json`. Sem estado (harness novo), passe
`--inicio <epoch ou ISO> --launcher-pid <pid> --work-root <dir>`.

## Saida

Em `--saida`:

- `relatorio.json` + `relatorio.md`: criterios, contagens por borda,
  reconexoes, RAM, eventos e o veredito PASS/FAIL.
- `amostras-ram.csv`: amostras de RSS do launcher.
- `launcher.stdout.txt` / `launcher.stderr.txt`: saida do launcher
  (so no modo spawn).
- `estado.json`: estado do harness (para retomar com `--anexar`).

Codigo de saida: 0 = PASS, 1 = FAIL, 2 = erro de argumentos.

## O que o harness NAO faz

- Nao edita `scripts/aceite_1_live_demo.py` nem nenhum arquivo do
  motor; nao cria/move/apaga sentinela diretamente. A unica escrita
  no work_root vem da parada planejada no fim da janela, feita pelo
  PARAR TUDO do proprio launcher (o stop server grava STOP_DONO,
  como desenhado) — e o relatorio registra que a parada foi do harness.
- Nao opera em REAL (DEMO por construcao do launcher).
- Nao registra segredo: `--pin`/`--pin-dpapi` sao redigidos em
  toda saida do harness.

## Backtest offline (item 4)

Baixa candles M15 da Deriv e roda o backtest offline sobre os dados
locais, reutilizando a logica deterministica do motor por import
(`engine.backtest.backtest_m15.simula_par/roda/relatorio` e
`PAYOUT_PADRAO` TOTAL 1.75 de `engine.backtest.payout_map`). Nada da
estrategia e copiado — pra nao divergir do motor.

### Status do download (honesto, 08/12/2026)

Em 08/12/2026 o download FOI validado ao vivo a partir desta VM:
coleta pública dos 25 pares, 5.554 velas cada, janela 2026-09-16
13:45 BRT → 2026-12-08 22:00 BRT, 113,4 s no total — e o backtest
rodou rc=0 sobre os dados reais (n=135.933, acerto 49,21% contra
breakeven 57,14%). Detalhes em
`analysis/relatorio-backtest-dados-reais-20261208.md`. Segue NÃO
sendo a prova do item 4: o critério vigente exige o primeiro
download real a partir do PC da recepção ou do Cloud Shell.

### Como baixar os candles

```bash
# de um ambiente com acesso WebSocket a Deriv:
python3 analysis/candles.py --pares frxEURUSD --saida analysis/dados
python3 analysis/candles.py --pares frxEURUSD,frxGBPUSD --saida analysis/dados --dias 182
```

Baixa via `ticks_history` (mesmo formato do motor, app_id registrado
"Omni Day Trade"), pagina pra tras em lotes de 5000 ate cobrir ~6
meses (~12.500 candles por par; forex fecha no fim de semana),
descarta o ultimo candle (incompleto) e grava em
`analysis/dados/<symbol>.json` (lista de `[epoch, open, high, low,
close]`, escrita atomica). Falha de rede/resposta = erro claro, nunca
dado inventado. Os dados ficam fora do git (`analysis/dados/` no
`.gitignore`).

### Como rodar o backtest

```bash
python3 analysis/backtest.py --candles analysis/dados --saida ./backtest-relatorio
python3 analysis/backtest.py --candles analysis/dados --saida ./backtest-relatorio --pares frxEURUSD --stake 1.0
```

Escreve `relatorio.json` + `relatorio.md` em `--saida` (deterministico:
chaves ordenadas, sem relogio). Saida 0 = ok, 1 = erro de dados,
2 = argumentos invalidos. Regras iguais ao backtest do motor (item 6):
entrada na abertura do candle seguinte ao sinal, expiracao de 15 min,
payout TOTAL, stake fixo, empate de fecho = devolucao (fora da
contagem). Metricas por par e no total: n trades, wins, losses,
win_rate, profit_total, EV por trade, profit factor, breakeven (do
payout) e win_rate vs breakeven.

### O que esta fora

Agentes LLM, Atlas e TimeMachine — igual ao backtest do motor. O
backtest nunca escreve em agents-memory, nunca alimenta aprendizado e
nunca toca no motor. O resultado e historico, NAO e garantia.

## Captura e delta do bug 16 (saldo/settle)

Instrumento somente-leitura: le status do painel local e o banco em
`mode=ro`/`query_only`, imprimindo uma linha `CAPTURA_BUG16 {...}` so
com agregados e numeros em whitelist (sem identificadores, segredos
ou horarios de ordem). A comparacao de tres leituras do mesmo settle
(pre, pos60, pos5m) prova o delta uma unica vez: settles +1 e depois
estavel, credito de payout no win e zero no loss, saldo estavel em
pos5m, wins/losses +1 no lado certo; repeticao vira
`settle_duplicado` e contrato que some sem settle vira
`settle_orfao`.

```bash
python3 -m analysis.prova_bug16 --rotulo base
python3 -m analysis.prova_bug16 --pre pre.txt --pos60 pos60.txt --pos5m pos5m.txt
```

Pasta da instalacao e URL do painel por `--base-dir`/`--base-url` ou
`OMNI_DAY_TRADE_HOME`/`OMNI_PANEL_URL`. Comparacao sai 0 = PASS,
1 = FAIL.

## Amostrador de campo (itens 5, 29 e 31)

Instrumento somente-leitura que substitui os amostradores soltos da
pasta de testes do PC de campo: le status do painel local e a lista
de processos da instalacao, grava uma linha JSON por amostra
(whitelist de campos, sem linha de comando, identificador ou segredo)
e resume o arquivo com `--resumir`. O papel de cada processo e
classificado pelo nome especifico do script antes de substring solta,
para o relay nao virar "motor" nem o runner virar "painel".

```bash
python3 -m analysis.amostrador_campo --saida amostras.jsonl --intervalo-s 60 --duracao-s 86400
python3 -m analysis.amostrador_campo --resumir amostras.jsonl
```

URL do painel e pasta da instalacao por `--base-url`/`--app-dir` ou
`OMNI_PANEL_URL`/`OMNI_DAY_TRADE_HOME`. Nao instala, nao reinicia e
nao escreve no app.
