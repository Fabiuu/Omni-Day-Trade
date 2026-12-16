# Ciclo noturno de evolução — spec do painel + contrato de dados

**Status:** contrato do motor DEMO reconciliado; painel da PR 2 implementado (#349); o motor publica versão/prova/troca pelo relay (chaves aditivas em odt_status) a partir de `cerebro_nocturno.json` no work_root, validado por `build_nightly_contract`; enquanto não houver registro válido de versão o relay omite as três chaves (sem null, sem `sem_dados`) e a seção do painel fica oculta. Automação completa ligada (issue 342): o launcher agenda o ciclo entre episódios na hora local, uma vez por data, com catch-up no mesmo dia; a execução faz reflexão, treina o candidato, prova walk-forward contra a versão ativa e troca automaticamente só se melhor pelo critério explícito da seção 6; senão mantém a ativa e tenta na noite seguinte. Registro auditável append-only em `cerebro_auditoria.jsonl` e estado interno em `cerebro_estado.json`, ambos no work_root.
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

O ciclo noturno é trabalho novo da v1.1.0, fora dos 20 itens anteriores.

## 2. O que o painel vai mostrar

**Tudo ATRÁS DA ENGRENAGEM, nada na tela principal** — mesmo padrão dos artigos de latência do item 13 (#299) e de estabilidade do item 12 (#301). O painel só LÊ o que o motor publica; nunca escreve no motor.

| Seção | Conteúdo |
|---|---|
| (a) Versão do cérebro | id da versão ativa, treinado até quando, faixa de dados do treino |
| (b) Última prova walk-forward | data, nova vs atual (métricas), vencedora |
| (c) Última troca | quando, versão antiga → nova, motivo — ou "sem troca, atual mantida" |
| (d) Lições da reflexão | por agente, por dia, texto |

Regras de exibição: sem dado publicado, a seção fica oculta/vazia (fail-closed, sem erro). Sem número inventado: sem amostra, mostra "sem dados". Nenhum texto de lição vaza PII (guarda `DOT[0-9]{8}` do #193 vale aqui também).

## 3. Contrato de dados do motor DEMO

Contrato reconciliado com a #339. Esta etapa treina apenas um candidato local em
sombra. Não publica peso ativo, não decide entrada e não muda o painel. Prova,
troca e agenda são etapas separadas. O motor fornece um objeto interno com este
formato e o relay o publica nas chaves aditivas `cerebro_versao`, `cerebro_prova`
e `cerebro_troca` de odt_status (migration `20261211000000_odt_status_cerebro.sql`),
lido de `cerebro_nocturno.json` no work_root quando houver dados reais; `licoes`
é lido da tabela `nightly_lessons` do ledger na operação mais recente, ordenado
por data de criação desc, deduplicado por agente+data+texto e cortado em 20 no
próprio relay (migration `20261211013000_odt_status_licoes.sql`), reescrito
inteiro a cada ciclo e publicado como `null` enquanto não houver lição válida —
o `null` apaga o bloco do ciclo anterior no upsert merge e o painel fica oculto. Enquanto não houver registro válido de
versão (arquivo ausente, deformado ou sem `active` válido), o relay omite as três
chaves — nunca publica `null` solto nem `sem_dados` — e a seção fica oculta;
a partir do primeiro registro válido, `cerebro_troca` é obrigatório e nunca null,
com `ultima_troca` omitida sem histórico.

O treino em sombra pode ler os arquivos de memória por papel e a outbox de
liquidações já vinculada à conta DEMO, à decisão e ao contrato. É uma chamada
local explícita, fora da entrada, não instalada/agendada. Sem prova válida ou
sem duas classes, não gera candidato. Votos e controles permanecem separados;
campos não registrados ficam ausentes e o rótulo vale só para o lado comprado.
A hora histórica de chegada da prova não está nessa outbox: este adaptador
atesta disponibilidade na leitura atual e não serve para walk-forward. O caminho
com corte histórico exige prova persistida com timestamp de ingestão.

```jsonc
// cerebro_versao — omitir enquanto não houver versão ativa
{ "id": "cerebro-20261210-0230", "treinado_desde": 1796774400,
  "treinado_ate": 1796860800, "dados_ate": 1796864400 }

// cerebro_prova — omitir se nunca houve prova; métricas calculadas nos mesmos casos
{ "data": 1796947200, "status": "melhor", "cobertura": 0.64, "estabilidade": 0.037,
  "nova":  { "versao": "cerebro-nova", "acuracia": 0.512, "n": 120,
             "retorno_liquido_por_stake": 0.028 },
  "atual": { "versao": "cerebro-atual", "acuracia": 0.520, "n": 120,
             "retorno_liquido_por_stake": 0.014 } }

// cerebro_troca — obrigatório, nunca null; ultima_troca é omitido se nunca ocorreu
{ "status": "sem_troca", "ultima_troca": { "versao": "cerebro-atual", "data": 1796864400 } }

// licoes — saída pelo trade_id interno; o identificador não aparece no JSON
[ { "agente": "favor", "data": 1796864400, "texto": "Exemplo de formato." } ]
```

- Datas: segundos inteiros UTC. `treinado_desde` e `treinado_ate` delimitam as datas
  de decisão cobertas pelo treino. `dados_ate` é o limite de conhecimento usado
  para selecionar evidência de treino. Hash e versão anterior ficam internos.
- `cerebro_prova.status`: `melhor`, `pior`, `empate` ou `amostra_insuficiente`.
  Só pode decidir a troca pelo retorno líquido por unidade de stake, nos mesmos
  casos com payout observado. Acurácia é apenas informativa. Cobertura é a
  fração dos casos elegíveis com observação pareada; estabilidade é uma medida
  não negativa da variação do retorno pareado nas janelas, a calcular na etapa
  de prova. Sem observações, as métricas indisponíveis são `null`, nunca zero
  inventado; cobertura zero indica nenhum caso pareado.
- `cerebro_troca.status`: `trocou`, `sem_troca`, `rollback` ou `sem_dados`.
  `ultima_troca`, quando presente, é a última versão adotada e a data UTC,
  independentemente do status da noite. Em `trocou` e `rollback` o histórico é
  obrigatório. `sem_troca` não se confunde com `sem_dados`.
- `licoes`: no máximo 20 por operação, da criação mais recente para a mais
  antiga, com desempate determinístico. Data é a **criação** em UTC, não a data
  da operação; o painel converte para Brasília. Lições legadas sem data de
  criação comprovada não são retrodatadas. Só saem agente, data e texto. O
  motor aceita na saída apenas os textos fixos de reflexão e os papéis
  elegíveis. Não entrega PII nem identificadores internos.
- A ausência de uma versão ativa ou de uma prova não é erro e não bloqueia
  entradas DEMO. Contratos inválidos são recusados antes de publicação.

### Prova local em sombra (sem autoridade de troca)

A projeção histórica do ledger usa a chegada mais tardia entre a prova de
liquidação e seu vínculo com a operação, preserva o corte temporal e não usa a
outbox de leitura atual. Um resultado sem stake, payout e lucro verificados não
vira retorno estimado. O lado comprado deve constar na prova vinculada ao
contrato, coincidir com o vínculo e com a direção da decisão. Os recibos do
produtor atual não gravam esse campo: a prova fica indisponível para esses
registros. Não preenche dados antigos.

O comparador recebe as escolhas previamente congeladas das duas políticas e
exige janelas de teste disjuntas, cortes crescentes e embargo informado pelo
chamador. Os cortes e escolhas são declarados, não atestam treino causal,
origem da política ou promovibilidade. Mede o retorno líquido observado por unidade de stake nos mesmos
casos. Cada janela exige contagem e cobertura mínimas explícitas; os valores não
são calibrados aqui. Se uma política escolher um lado sem resultado observado,
o caso permanece elegível, mas não entra no retorno pareado. Se só existe o lado
comprado, duas escolhas iguais empatam naquele caso e escolhas divergentes
reduzem a cobertura. Não há prova de vitória em divergências nessa fonte.

O relatório em sombra não troca o modelo nem aplica pesos, mesmo quando uma
comparação offline é favorável. O contrato valida uma proposta fornecida com os
onze papéis e normaliza os valores para o piso 0,90. Não há produtor integrado
que derive a proposta dos coeficientes do candidato, nem consumidor ativo. Esta
fatia não liga scheduler, launcher, promoção ou painel.

## 4. Plano das próximas PRs (Muse)

| PR | Escopo | Arquivos |
|---|---|---|
| **PR 2** — painel versão/prova/troca ✅ implementada (esta PR; o relay ainda não publica as chaves — o painel lê quando publicar e fica oculto enquanto ausente) | Seções (a), (b), (c) atrás da engrenagem | `web/lib/` + gear + `web/tests/` (fixtures, como latência/estabilidade) |
| **PR 3** — painel lições ✅ implementada (esta PR; o relay ainda não publica a chave `licoes` — o painel lê quando publicar e fica oculto enquanto ausente) | Seção (d) atrás da engrenagem | `web/` + `web/tests/` |
| **PR 4** — relatório offline do ciclo | Relatório em `analysis/` (lições, versões, provas e trocas ao longo do tempo, com recortes) | `analysis/` + `tests/analysis/` + relatório `.md`/`.json` |

Ordem: PR 1 (este spec) → PR 2 e PR 3 depois do contrato fechado com o motor (uma PR por vez) → PR 4 só depois de noites acumuladas (precisa de histórico). Cada PR com testes e o mesmo gate.

## 5. Restrições

- **Só** `web/` + `analysis/` + `docs/` + `tests/` (+ `tests/analysis/`). **Nunca** tocar motor/`engine`, runner, stake, `engine/storage/schema.sql`, fixtures compartilhadas ou prompts; se precisar de mudança no motor, pedir ao Quest.
- PRs pequenas, uma por vez; **full green + JUnit B=0** (lido no junit, nunca só o status da CI); `MAPA_MODULOS.md` checado; **sem módulo duplicado** (estender o existente, nunca criar `_v2`).
- **Só DEMO, só free tier, nunca REAL.** Nada de plano pago, nada de login novo pago.
- O ciclo noturno não para o item 13/14 em andamento.

## 6. Automação completa (issue 342)

Implementação em `engine/agents/memory_runtime.py` (`run_nightly_cycle`),
agendada pelo launcher contínuo entre episódios e consumida pelo runner
via `ODT_CICLO_NOTURNO=1` no perfil de fábrica (opt-out explícito
`ODT_CICLO_NOTURNO=0` só no processo do launcher). Só DEMO, modelo
linear local, sem LLM e sem serviço pago.

- **Agenda:** 02:30 America/Sao_Paulo, uma execução por data local;
  lançamento depois da hora no mesmo dia executa em atraso uma vez;
  falha não derruba o loop e a próxima noite tenta de novo.
- **Reflexão + treino:** lições do dia anterior no ledger e candidato
  retreinado com os casos DEMO verificados da outbox vinculada.
- **Prova walk-forward:** casos de teste decididos depois do corte de
  dados da versão ativa, em 3 janelas cronológicas disjuntas; o
  candidato de cada janela é retreinado só com casos conhecidos até o
  início da janela menos embargo de 900 s. Cada política é um porteiro
  sobre o lado comprado observado: aceita quando a probabilidade
  prevista atinge o breakeven do payout (1/payout), abstém caso
  contrário; retorno por stake é lucro observado/stake ao aceitar e
  zero ao abster. Sem versão ativa, a referência é aceitar tudo. O
  lado não comprado nunca é inferido.
- **Critério de troca (explícito, sem exceção):** amostra pareada
  mínima de 20 casos, cobertura mínima de 0,5, ao menos 2 janelas
  válidas e retorno médio do candidato acima do atual por mais de
  0,005 por stake. Fora disso mantém a ativa (`sem_troca`) e tenta na
  noite seguinte; amostra insuficiente nunca troca.
- **Pesos:** os pesos do cérebro derivam dos coeficientes por papel e
  compõem sobre a rota vigente; peso mínimo 0,90 em todas as rotas
  (Beta, fator numérico, scorecard, regime e cérebro), aplicado de
  novo no peso final antes do select. Nenhum papel perde voz e nada
  trava por taxa de acerto.
- **Auditoria:** uma linha JSON por execução em
  `cerebro_auditoria.jsonl` (data local, reflexão, n de casos,
  candidato, ativa, prova, troca e motivo), sem identificador de conta
  ou contrato; `cerebro_estado.json` guarda artefato ativo e pesos;
  `cerebro_nocturno.json` segue o contrato da seção 3 para o painel.
