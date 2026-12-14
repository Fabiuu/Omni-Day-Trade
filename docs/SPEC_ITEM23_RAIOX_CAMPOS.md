# Spec item 23 — campos novos do raio-x (painel)

Estado: pagina raio-x entregue no item 22 (#446), lendo somente
`/api/forex/relay/trades` e `/api/forex/relay/status`, refresh no
maximo a cada 30s com a aba aberta, estados vazio/erro honestos.

## Campos pedidos (dependem de contrato publico novo)

- votos por agente da operacao (CALL/PUT/ESPERAR) e confianca;
- payout no momento da entrada e breakeven;
- quorum sim/nao e forcada sim/nao;
- lado comprado confirmado pela corretora, quando existir prova;
- resultado e horario de liquidacao.

## Regras

- Campo novo so entra na pagina quando existir no contrato publico
  da API; sem campo, a pagina mostra ausencia, nunca inventa valor.
- Nenhum identificador de conta ou contrato no painel publico.
- Pagina leve: sem polling agressivo, refresh sob demanda ou 30s.
- Teste de render + vazio/erro para cada campo novo.

## Aceite

- Campos acima visiveis quando a API os entregar; ausencia honesta
  quando nao entregar; CI full green com JUnit B=0.
