# Dry 3: estudo base M15 + NUMERICO (ordem DONO)

Perfil fixo do launcher neste pacote: WARMUP, ATLAS_USD_FEED, APRENDIZADO_LLM,
STOOQ_FNG, ATLAS_CALIBRA, ATLAS_MOEDAS (dry 2 verde 17:00 BRT). A flag desta
etapa e ODT_APRENDIZADO_NUMERICO=1, so por ENV do dry (NAO esta no perfil
fixo ate o dry passar). ODT_GRAFICO, ODT_PRE_TREINO ficam OFF. Sem mudanca no
motor: o estudo base ja liga sozinho com NUMERICO=1 (docs/v22x36f_flags.md).

## Passo unico: dry 3 constroi o cache do zero (ordem decisão registrada)
Como no PC do DONO: o proprio runner constroi o cache na primeira subida.
Rode o dry normal (-Etapa Dry -UniversoForexCompleto) com
ODT_APRENDIZADO_NUMERICO=1 so no processo do dry. Nenhum hook, nenhuma
semente. O custo e separado pelo log, sem mexer em decisao.

Marcas do estudo base: <work>\base-study-marcas.jsonl (append-only, uma linha
JSON por evento). Eventos: inicio, coleta_fim (coleta_s, velas), compute_fim
(compute_s, ok), gravado (celulas), cache_hit. Cada linha tem epoch, symbol,
ws_mb e ram_sistema_pct.
- Custo do cache: do primeiro "inicio" ate o ultimo "gravado"; coleta_s e
  compute_s por par; ram_sistema_pct ao longo do periodo.
- Dry NUMERICO rodando: runner-ram-metrics.csv e timestamps do cycle-log no
  mesmo intervalo. Compare a janela do estudo base contra o resto.
Limite: ws_mb e do processo pai do runner; o compute roda em filho do pool,
entao o RSS do filho nao e isolado. A RAM do SISTEMA (%) e a medida valida.

Novo log: <work>\payouts-borda.jsonl (append-only): {epoch, symbol,
payout_gross, payout_liquido} por consulta de payout de borda. So observa:
teste prova decisoes identicas (cache byte-identico com marcas funcionando
ou falhando).

## Leveza e guard de RAM (DONO)
- Guard de RAM 95% e aviso 92% (antes 85/84), configuraveis:
  scripts\evidencia_harness\ram_guard_amostrador.ps1 -OutDir <out>
  [-AvisoPct 92] [-GuardPct 95] [-IntervaloS 2] ou env ODT_RAM_AVISO_PCT /
  ODT_RAM_GUARD_PCT. Amostra a cada 2 s em ram-samples.jsonl: runner e
  filhos (pid, ws_mb), total e WS do Chrome, 6 maiores processos. Cruzar o
  guard cria ENCERRAR_RUNNER em trial*\work. Substitui o bloco de 85% dos
  task bodies antigos. Pare criando <out>\ram-guard-stop.
- Runner: work\ram-fases.jsonl a cada 2 s com a FASE (ultima marca do
  estudo base: inicio, coleta_fim, compute_fim, gravado, cache_hit) e o par,
  ws_mb do runner, filhos do pool (pid:ws_mb) e ram_sistema_pct. Cruze com
  base-study-marcas.jsonl.
- Pool de compute: 1 worker (ODT_POOL_COMPUTE_WORKERS, 1..4) e filho
  reciclado a cada 8 tarefas. Cache gravado por par, atomico (tmp+replace).
  Velas/estudo liberados apos cada par. _sinais_frame usa arrays float64 em
  vez de uma Series por linha: sinais e estudo identicos (teste).
- Medir tambem o numerico com o cache ja pronto: rodar o dry de novo no mesmo
  dia (UTC); sem coleta, so cache_hit nas marcas.
- Lag: avisar se passar de 1 s perto da borda.

## Opcionais (nao usados por padrao)
- -SeedBaseStudyDir <pasta> no controlador: copia cache do dia antes do
  runner (scripts/seed_base_study.py), fail-closed. Fica fora do dry 3.
- scripts\evidencia_harness\dry3_cache_m15_medida.py --work-root <work>
  --out medida-cache-m15.json: medidor avulso do custo do cache.

## Bandeja
O Iniciar-Omni.bat chama ops\painel\omni-tray.ps1 com -InstallDir; a
bandeja le <InstallDir>\work\alerta-queda.json sozinha, sem config manual
(aviso apenas; arquivo com mais de 3 h conta como sem alerta).

## O que so o Windows prova
RAM real do sistema, tempo de coleta pela rede da maquina e o dry em si.
Aqui so ha teste unitario do medidor e do formato do cache (sem rede Deriv).
