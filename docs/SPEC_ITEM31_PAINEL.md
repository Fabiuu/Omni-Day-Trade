# Spec item 31 — painel leve no PC de teste

O painel roda junto do motor num PC de 8 GB. Regras de leveza:

- Nenhuma aba nova faz polling agressivo: refresh sob demanda ou no
  maximo a cada 30s, e somente com a aba aberta.
- Listas limitadas (ex.: ultimas 50 operacoes), sem render loop.
- Estado vazio/erro honesto em toda fonte; nunca inventar dado.
- Sem biblioteca pesada nova no front sem justificativa de tamanho.

## Aceite

- Abas novas seguem o padrao acima com teste de render; CI full
  green com JUnit B=0.
