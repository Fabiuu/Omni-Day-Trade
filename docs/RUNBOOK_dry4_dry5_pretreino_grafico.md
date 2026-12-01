# Dry 4 (PRE_TREINO), dry 5 (GRAFICO) e dry 3 quente (decisão registrada)

decisão registrada: 18h-21h BRT, mercado fechado, a automação roda dry 4
e dry 5, um por vez, e as 21:00 BRT repete o dry 3 com cache quente. Soak so
depois. DEMO apenas, 1 Codex, sem subagentes, sem merge na main.

## Perfil e flags
Perfil fixo do launcher neste pacote: WARMUP, ATLAS_USD_FEED, APRENDIZADO_LLM,
STOOQ_FNG, ATLAS_CALIBRA, ATLAS_MOEDAS. Nenhuma das flags abaixo esta no
perfil: entram SO por env do processo do dry, ate o dry ser aprovado.

| Dry | Flag por env | Resto |
|-----|--------------|-------|
| 4 | ODT_PRE_TREINO=1 | ODT_GRAFICO e ODT_APRENDIZADO_NUMERICO ausentes |
| 5 | ODT_GRAFICO=1 | ODT_PRE_TREINO e ODT_APRENDIZADO_NUMERICO ausentes |
| 3 quente (21:00) | ODT_APRENDIZADO_NUMERICO=1 | repetir no MESMO dia UTC com o cache do dry 3 frio |

O dry 5 liga o estudo base (ODT_GRAFICO ou NUMERICO): o cache M15 do dia e
reaproveitado (cache_hit) se o work for o mesmo dia; num trial novo ele
reconstroi do zero e as marcas mostram o custo.

## Guard de RAM e amostragem (valem para os tres)
scripts\evidencia_harness\ram_guard_amostrador.ps1 -OutDir <out>
(aviso 92%, guard 95%, 2 s; env ODT_RAM_AVISO_PCT/ODT_RAM_GUARD_PCT). O alerta
do monitor (scripts\aceite_5_monitor.py) usa o mesmo aviso, 92%, so aviso.
Runner: work\ram-fases.jsonl (fase, par, ws_mb do runner, filhos do pool,
ram_sistema_pct) e work\base-study-marcas.jsonl.
Pool de compute: 1 worker (ODT_POOL_COMPUTE_WORKERS).

## O que medir por dry
- RAM: pico do sistema, runner e filhos (ram-samples.jsonl, ram-fases.jsonl),
  Chrome separado. Mercado fechado: sem dispatch, so carga da flag.
- Lag: max do lag de loop e tempo do ciclo; avisar se passar de 1 s perto da
  borda.
- Dry 3 quente vs frio: tempo do estudo base (cache_hit vs
  inicio..gravado nas marcas), RAM e latencia lado a lado, mais a
  decisao com NUMERICO e a calibracao (ATLAS_CALIBRA) exercitadas.
- payouts-borda.jsonl continua gravando; o backtest usa o mais recente.

## Aprovacao
Cada flag so entra em _PERFIL_ENV_FIXA depois do proprio dry aprovado pelo
DONO. Ate la, so por env. "Pular entrada com confianca baixa" segue
OFF. Nunca dois motores na conta.

## O que so o Windows prova
RAM real, lag real, carga de cada flag, o PS1 do guard e a bandeja. Aqui so
ha testes unitarios e de formato.
