# Ciclo noturno de evolução — spec do painel + contrato de dados

**Status:** spec + contrato PROPOSTO. Só documentação; nenhum código, teste, flag ou motor muda nesta PR.
**Ordem:** 14:08 BRT 10/12/2026. **Divisão:** motor = Instinct; analysis/web (painel) = Muse. Sem cruzar trabalho.
**Base:** main `6f35c5d` (merge da #338, item 14).

## 1. Contexto — a ordem vigente

A v1.1.0 vem de fábrica com um **ciclo noturno de evolução automático**, ligado e funcionando na instalação, sem ação manual:

1. **Reflexão** — cada agente relê as operações do dia, escreve lições em texto e grava numa memória compartilhada que todos leem.
2. **Treino** — um modelo leve único, o **'cérebro do Omni'** (ex.: LightGBM, local, grátis), recebe os votos dos 11 + features de todas as áreas e se retreina com o histórico acumulado.
3. **Prova automática** — walk-forward comparando a nova com a atual nos dias mais recentes.
4. **Troca automática** — se a nova for melhor, troca; senão mantém a atual e tenta na noite seguinte.

APIs externas (Nemotron, Groq, notícias, Deriv) seguem iguais; o ciclo é uma camada interna a mais. Os agentes mantêm a visão própria; o cérebro aprende em quem confiar.

**Regras (ordem vigente):** peso mínimo 0,90; nenhum agente perde voz; nada travado por % de acerto. Só DEMO, só free tier, leve em RAM/CPU (roda de madrugada, ocioso).

**Estado em 10/12:** 20/20 itens da v11 com código na main; 18/20 feitos e provados offline (faltam item 2, taxa observada no PC/painel, e item 13, três rodadas). O ciclo noturno é trabalho novo da v1.1.0, fora dos 20.

## 2. O que o painel vai mostrar

**Tudo ATRÁS DA ENGRENAGEM, nada na tela principal** — mesmo padrão dos artigos de latência do item 13 (#299) e de estabilidade do item 12 (#301). O painel só LÊ o que o motor publica; nunca escreve no motor.

| Seção | Conteúdo |
|---|---|
| (a) Versão do cérebro | id da versão ativa, treinado até quando, faixa de dados do treino |
| (b) Última prova walk-forward | data, nova vs atual (métricas), vencedora |
| (c) Última troca | quando, versão antiga → nova, motivo — ou "sem troca, atual mantida" |
| (d) Lições da reflexão | por agente, por dia, texto |

Regras de exibição: sem dado publicado, a seção fica oculta/vazia (fail-closed, sem erro). Sem número inventado: sem amostra, mostra "sem dados". Nenhum texto de lição vaza PII (guarda `DOT[0-9]{8}` do #193 vale aqui também).

## 3. Contrato de dados — PROPOSTO

> **Isto é uma proposta.** O Quest reconcilia com o plano do motor da Instinct. O painel vai ler o que o motor publicar, não o contrário: se o plano do motor usar outras chaves ou formatos, o painel se adapta a elas e este spec é atualizado na PR de painel correspondente.

Convenção seguida: chaves **aditivas** publicadas pelo relay em `odt_status` (coluna jsonb), como `latencia` (item 13) e `calibracao_estabilidade` (item 12) — ver `web/lib/relay-painel.ts` (`validarLatencia`, `validarCalibracaoEstabilidade`) e `docs/MAPA_MODULOS.md`.

Proposta de chaves:

```jsonc
// cerebro_versao — versão ativa do cérebro
{ "id": "cerebro-20261210-0230", "treinado_ate": 1765332600, "dados_ate": 1765332600 }

// cerebro_prova — última prova walk-forward (nova vs atual)
{ "data": 1765332600,
  "nova":  { "versao": "cerebro-20261210-0230", "acuracia": 0.512, "n": 1200 },
  "atual": { "versao": "cerebro-20261209-0230", "acuracia": 0.498, "n": 1200 },
  "vencedora": "nova" }

// cerebro_troca — última troca; null quando não houve troca na noite
{ "data": 1765332600, "de": "cerebro-20261209-0230", "para": "cerebro-20261210-0230", "motivo": "nova melhor no walk-forward" }

// licoes — lições da reflexão (lista, mais recente primeiro)
[ { "agente": "Hikari", "data": 1765320000, "texto": "..." } ]
```

- Epochs em segundos UTC; `treinado_ate` / `dados_ate` delimitam o treino (nunca dado futuro).
- `vencedora`: `"nova"` | `"atual"` | `"empate"` (empate = mantém a atual).
- `licoes`: texto livre por agente; o motor limita tamanho/quantidade por noite (teto a definir no plano do motor) para não estourar o relay.
- **Validação fail-closed no painel** (padrão `relay-painel.ts`): tipo errado, campo ausente ou valor fora do domínio → `null` (seção oculta/vazia). Nunca quebra o painel, nunca usa valor inválido.
- **Sem coluna nova sem migration versionada** (padrão #312: migration em `supabase/migrations/` + `notify pgrst, 'reload schema'`). Se o motor preferir publicar as lições por outro canal (ex.: arquivo/endpoint próprio), o painel lê de lá e o contrato é atualizado aqui.

## 4. Plano das próximas PRs (Muse)

| PR | Escopo | Arquivos |
|---|---|---|
| **PR 2** — painel versão/prova/troca | Seções (a), (b), (c) atrás da engrenagem | `web/lib/` + gear + `web/tests/` (fixtures, como latência/estabilidade) |
| **PR 3** — painel lições | Seção (d) atrás da engrenagem | `web/` + `web/tests/` |
| **PR 4** — relatório offline do ciclo | Relatório em `analysis/` (lições, versões, provas e trocas ao longo do tempo, com recortes) | `analysis/` + `tests/analysis/` + relatório `.md`/`.json` |

Ordem: PR 1 (este spec) → PR 2 e PR 3 depois do contrato fechado com o motor (uma PR por vez) → PR 4 só depois de noites acumuladas (precisa de histórico). Cada PR com testes e o mesmo gate.

## 5. Restrições

- **Só** `web/` + `analysis/` + `docs/` + `tests/` (+ `tests/analysis/`). **Nunca** tocar motor/`engine`, runner, stake, `engine/storage/schema.sql`, fixtures compartilhadas ou prompts; se precisar de mudança no motor, pedir ao Quest.
- PRs pequenas, uma por vez; **full green + JUnit B=0** (lido no junit, nunca só o status da CI); `MAPA_MODULOS.md` checado; **sem módulo duplicado** (estender o existente, nunca criar `_v2`).
- **Só DEMO, só free tier, nunca REAL.** Nada de plano pago, nada de login novo pago.
- O ciclo noturno não para o item 13/14 em andamento.
