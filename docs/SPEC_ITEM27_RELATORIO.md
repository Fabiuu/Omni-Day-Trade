# Spec item 27 — relatorio offline consolidado

Reaproveita os relatorios existentes em `analysis/` (acerto x
breakeven, backtest com dados reais, retreino cronologico,
walk-forward) sem duplicar calculo.

## Entrega

- Indice unico dos relatorios offline com data, n, taxa e breakeven
  de referencia, gerado a partir dos JSON ja versionados.
- Sem dado novo: relatorio ausente aparece como pendente, nunca zero.
- Somente leitura; nenhum acesso ao motor ou a conta.

## Aceite

- Indice gerado dos artefatos existentes, numeros conferem com os
  JSON de origem; CI full green com JUnit B=0.
