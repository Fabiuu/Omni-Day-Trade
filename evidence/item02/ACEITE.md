# Item 2: aceite da medição de acerto DEMO (9/12)

Modo: DEMO (conta virtual da Deriv), sem conta real.

## Resultado

Recorte de 9/12/2026 (horário de Brasília), coletado somente leitura no PC de operação em 10/12 e publicado na PR #346 (merge squash `92843760`).

| Medida | Resultado |
| --- | --- |
| Acerto DEMO | 2/2 (100%), n=2. Wilson 95%: 34,2% a 100%. Amostra pequena (n=2), não trava a fila. |
| Idade do candle do feed da Deriv ao chegar (log do dia, motor inteiro) | n=219, mediana 69,7 s, p95 88,6 s. É a idade do dado do feed, não o tempo de resposta da API. |
| Sonda da API Deriv (tempo de resposta) | n=287, mediana 0,9 s, p95 1,0 s. |
| Prova de DEMO | `account_type=demo` na resposta da Deriv. |

Os 2 trades do dia foram confirmados pelo cruzamento Deriv profit_table x ledger do Omni x cycle-log do motor. Nenhum registro individual foi publicado: sem identificadores individuais e sem dado de conta no repo público.

## Fonte e checksums

Os números vieram do log + cruzamento com a Deriv, **não** do medidor. A rota `/continuo/medidor-acerto` retornou 404 na instalação (a porta 3100 respondeu, mas a rota não; nada escutando na 8100). O diagnóstico está pendente na issue #347.

- SHA-256 do `cycle-log.jsonl` (fonte, coletado somente leitura em 10/12): `eef198e967d6929e444e6dbff9fac7f975210f94fdf052fe4c16cde268cabe12`.
- SHA-256 do recorte privado com a coluna `conta=DEMO`: `542616fbcaf0ab0e60e87b09c6eb3fb5c9f75aad28851af1c367c2fa61633043`. O checksum verifica o arquivo, não o tipo de conta; o recorte completo permanece privado, fora do repo.

## Pendente

- A rota do medidor `/continuo/medidor-acerto` retornar 200 na instalação (issue #347). Sem ela, não há taxa do medidor por par, hora, direção e agente.
- Amostra maior: n=2 é insuficiente para estimar a taxa real de acerto; o intervalo de Wilson (34,2% a 100%) reflete a incerteza. A medição deve ser repetida com mais trades antes de qualquer conclusão sobre a taxa.
