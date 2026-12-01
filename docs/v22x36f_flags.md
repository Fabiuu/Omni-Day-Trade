# v22x36f - mapa de flags (instalador final)

Ordem DONO: o candidato final sai com TODAS as flags de
aprendizado ligadas, exceto "pular entrada com confianca baixa" (OFF).
O DRY unico e a suite final rodam com o conjunto do instalador.

| flag | default dev | instalador | efeito |
| --- | --- | --- | --- |
| ODT_APRENDIZADO_LLM | OFF | ON | memoria de aprendizado no prompt das LLMs + pesos aprendidos por agente/par no select |
| ODT_APRENDIZADO_NUMERICO | OFF | ON | Kairo aprende peso por indicador (confianca em [0.3,0.9] + fator redutor no peso, nunca gate); priors do estudo de base no Beta; Azathoth longo: MC com returns M1 de ~2 semanas (cache diario Deriv read-only, sem cache = janela curta) |
| ODT_ATLAS_USD_FEED | OFF | ON | probe do proxy USD (pre-existente, necessario pro Atlas) |
| ODT_ATLAS_MOEDAS | OFF | ON | Atlas forca por moeda nos 25 pares (pares sem USD ajustam) |
| ODT_ATLAS_CALIBRA | OFF | ON | teto do ajuste Atlas calibrado pelo acerto historico (0.5..1.0 x 0.05) |
| ODT_PRE_TREINO | OFF | ON | item 13a/b: playbook M15 consolidado + checklist do papel nos 6 LLMs (linha FinGPT so no Fumi) |
| ODT_GRAFICO | OFF | ON | grafico 2/4: estudo calculado (7 sinais + entry_discipline 13c) com peso aprendido, so modula confianca, nunca gate; resumo do estudo de base M15 longo nas 5 LLMs de direcao |

Estudo de base (DONO): sem flag propria - o recalculo
diario do cache M15 longo (~52 dias/par, read-only Deriv, cache em
disco no work_root) roda quando ODT_GRAFICO=1 OU
ODT_APRENDIZADO_NUMERICO=1. Os priors por sinal/hora entram no Beta
dos pesos (kwarg prior_rate, limitado a PRIOR_OPS=30 ops, default
0.5 byte-identico) sob ODT_APRENDIZADO_NUMERICO; o resumo entra nas
5 LLMs de direcao sob ODT_GRAFICO. Sem cache = neutro (fail-closed).
| pular entrada com confianca baixa | OFF | OFF | excecao aprovada 13:11: parametro confianca NAO liga no instalador |
