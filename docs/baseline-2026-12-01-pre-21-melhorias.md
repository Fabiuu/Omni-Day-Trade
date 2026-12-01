# Baseline pre-21-melhorias — trades 01/12/2026 (DEMO)

Corte: 01/12/2026 15:13 EST (18:13 UTC). Fonte: omni.db do PC de ops, leitura
read-only (uri mode=ro), `settle_epoch >= meia-noite local do PC`. Numeros
PROVADOS por query direta; metodo reproduzivel abaixo. Sem nenhuma hipotese
nos numeros deste arquivo.

## Total do dia (ate o corte)

- 31 trades liquidados: **13 won / 18 lost = 41,9% de acerto**.
- Fora do corte: 1 intent `bought_unrecorded` (sem settlement ate o corte) e
  1 `resolved_no_buy` (orfa do incidente, resolvida 13:31 sem ordem).
- 30 intents criadas hoje com settle hoje + 1 criada ontem liquidada hoje.

## Acerto por par (PROVADO)

| Par | won | lost | acerto |
|---|---|---|---|
| frxAUDCAD | 2 | 0 | 100% |
| frxAUDCHF | 0 | 1 | 0% |
| frxAUDJPY | 0 | 1 | 0% |
| frxAUDNZD | 0 | 1 | 0% |
| frxAUDUSD | 0 | 2 | 0% |
| frxEURCAD | 0 | 1 | 0% |
| frxEURCHF | 0 | 1 | 0% |
| frxEURGBP | 0 | 2 | 0% |
| frxEURJPY | 1 | 0 | 100% |
| frxEURUSD | 0 | 1 | 0% |
| frxGBPAUD | 2 | 2 | 50% |
| frxGBPCAD | 1 | 1 | 50% |
| frxGBPCHF | 1 | 0 | 100% |
| frxGBPJPY | 1 | 0 | 100% |
| frxGBPNZD | 0 | 1 | 0% |
| frxGBPUSD | 1 | 0 | 100% |
| frxNZDUSD | 0 | 1 | 0% |
| frxUSDCAD | 3 | 0 | 100% |
| frxUSDCHF | 0 | 1 | 0% |
| frxUSDJPY | 1 | 2 | 33% |

## Acerto por hora UTC da entrada (PROVADO)

| Hora UTC | won | lost |
|---|---|---|
| 02 | 1 | 0 |
| 03 | 0 | 3 |
| 04 | 3 | 0 |
| 05 | 0 | 2 |
| 06 | 1 | 2 |
| 07 | 2 | 1 |
| 08 | 1 | 0 |
| 09 | 1 | 2 |
| 10 | 1 | 2 |
| 11 | 0 | 2 |
| 12 | 0 | 3 |
| 13 | 1 | 0 |
| 18 | 1 | 0 |
| 19 | 1 | 1 |

(Sem trades entre 14h-17h UTC no corte.)

## Acerto por agente — INDISPONIVEL no corte (PROVADO a indisponibilidade)

- Tabela `votes` existe (signal_id, agent_name, approve, confidence) mas esta
  VAZIA (0 linhas) — votos nao estao sendo persistidos no DB.
- `agent_scores` (agent_name, regime, wins, losses) e acumulado sem recorte de
  data — nao isola o dia.
- Sem arquivo de uso por agente em work\ (ODT_USO_POR_AGENTE nao gerou trilha
  consultavel ate o corte).
- Para medir as 21 melhorias por agente, antes e preciso ligar a persistencia
  de votos/uso por agente — gap registrado como pre-requisito da medicao.

## Metodo (reproducao)

- Por par/hora: `order_intents JOIN decisions JOIN signals`,
  `settle_epoch >= <meia-noite local>`, group by symbol / (epoch%86400)/3600.
- Total por estado: `order_intents` group by state (created_ms >= meia-noite)
  e group by settle_status (settle_epoch >= meia-noite).
