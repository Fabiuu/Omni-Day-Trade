# HANDOFF fase 0 (medidor + flags) — uma fatia por sessao

## Plano F1-F4 + criterio (ordem vigente, sem DDL temporario)

Ordem de execucao: F3 -> #96 (migracao PRAGMA user_version) -> F1 -> F2 -> F4.

- F3 (PR #99): criterio PURO de desligar em engine/storage/criterio_desligar.py.
  Regra: amostra suficiente (n_ops >= 30 OU dias >= 3) E performance PIOR que o
  baseline do MESMO segmento (par, horario) -> decisao 'desligar' + aviso pronto.
  Metrica: EV medio (taxa de acerto quando EV ausente). Fail-closed: entrada
  invalida levanta ValueError; sem baseline comparavel = amostra_insuficiente.
- #96: runner de migracao com PRAGMA user_version (omni.db hoje NAO tem
  user_version; connect() roda schema.sql + ensure_cut_epoch + migra_conta_v22n;
  medidor_acertos e criada em runtime). Pre-requisito da #8 e do instalador final.
- F1: tabela episodio_flags SOBRE a migracao (sem CREATE temporario adiantado).
- F2: medidor segmentado tambem POR FLAG (consome episodio_flags).
- F4: switching real (desliga a flag de fato) — SO com diff pro dono antes.
- Fase A: so depois da F4 e da suite em 0 falhas.

Criterio de desligar (texto vigente): (n_ops >= 30 ou dias >= 3) vs baseline do
mesmo par/horario, performance pior COM MARGEM (diff > K erros-padrao, K
parametrizado, default 1; EV: erro-padrao da media com desvio informado, senao
binomial do acerto) -> desliga e avisa; religar so com OK do dono. Levemente
pior (ex.: 55% vs 56% com 30 ops) = ruido, mantem ligada.

## Historico de sessoes (antigo)


Leia /home/vscode/codex_task_fase0.txt para as REGRAS completas (heredoc, sem subagentes, commit+push por grupo pequeno, zero PII, fail-closed, INVENTARIO no mesmo commit se o grafo mudar, suite full = Actions).

## Feito
- 0211458: engine/storage/medidor_acerto.py (agregacao por par/hora/direcao/agente) + tests/test_medidor_acerto.py
- 2781215: engine/storage/flags_episodio.py (ODT_FLAG_*: default ligada, invalida recusa, registro por episodio) + tests/test_flags_episodio.py
- f733e51 (WIP): rota readonly /continuo/medidor-acerto quase pronta em engine/api/continuo_readonly.py (+58) e medidor_acerto.py (+75); conftest.py ajustado

## Falta (nesta ordem, uma fatia por sessao)
1. Rota readonly: consertar o `import time` faltante (a sessao anterior parou aqui), apagar conftest.py.backup (lixo de sessao), rodar tests/test_medidor_acerto.py e tests/test_flags_episodio.py com /home/vscode/venv312/bin/pytest e commit+push
2. PR draft com gh (titulo sem PII, corpo com checklist das entregas) + comentar na issue #63 o que foi entregue SEM fechar a issue + reportar o URL

## Arquivos-alvo
- engine/api/continuo_readonly.py (rota)
- engine/storage/medidor_acerto.py, engine/storage/flags_episodio.py
- engine/storage/continuo_status.py (registro da rota, se aplicavel)
- tests/test_medidor_acerto.py, tests/test_flags_episodio.py

## Sessao 6 (01/12 22:38-23:04 EST)
- Fatia 1 em andamento: medidor_acerto.py + test_medidor_acerto.py modificados (rota readonly), SEM commit. Sessao morreu ~23:04 apos ~68k tokens ("Vou limpar o banco e testar novamente" e parou).
- Proxima sessao: continuar a fatia 1 (verificar o que mudou com git diff, rodar os 2 arquivos de teste com /home/vscode/venv312/bin/pytest, commit+push). Depois fatia 2 (PR draft + comentario na #63).

## Sessao 7 (Driver, 02/12 ~23:34 EST) — FATIA 1 FECHADA
- flags_episodio.py: FLAGS_VALIDAS agora com prefixo ODT_FLAG_ completo (bug: validacao comparava nome prefixado contra conjunto sem prefixo e recusava TODA flag); ValueError deliberado nao e mais embrulhado em flag_erro_; valida_flags_episodio agora mescla defaults (todas True) com env.
- medidor_acerto.py: _le_operacoes usa JOIN order_intents -> decisions -> signals (schema real conferido no omni.db do PC: order_intents NAO tem symbol/direction); antes o SELECT quebrava e o fail-closed escondia retornando 0 segmentos.
- tests: fixture recriada com signals+decisions coerentes e epochs UTC alinhados as horas esperadas; test_flags_conjunto_validas alinhado ao prefixo.
- continuo_readonly.py + arquivos novos: 18 F401 removidos (imports nao usados; nenhum side-effect/fixture/patch-target).
- INVENTARIO regenerado no mesmo commit (grafo mudou com os modulos novos).
- Local: 13 passed (medidor+flags), ruff F821/F401 limpo, test_inventario 3 passed. Prova final = Actions.
## Falta
1. Fatia 2: PR draft + comentario na issue #63 (sem fechar).

## Itens ordenados pelo dono em 02/12 (10:56 EST), posicao definida 10:59 e rotulos corrigidos 11:04 EST
Cada item tem flag propria (default LIGADA, ODT_FLAG_*) e medidor. Tudo no repo, entra na fase A pelo instalador final; nada e aplicado na PC. Wiring, runner e contrato do voto: diff ao dono antes do merge. A fila atual segue sem interrupcao.
- (a) carimbar as flags ativas no cycle-log: entra junto da F2 (base do medidor por flag).
- (c) consolidado de memoria + log de hash/resumo do bloco de memoria e pre-treino injetado no prompt: trilha de correcoes ANTES da fase A (defeito; o log e como se prova que a memoria volta ao prompt). ODT_MEMORIA_CONSOLIDADA=1 mas a pasta consolidado nao existe com 539 registros. Achar a causa por traceback/log (hipotese a provar: a gravacao esta dentro de try que engole falha), corrigir, provar com teste. Escopo ampliado em 02/12 11:07:20 EST: trocar o 'engole Exception' por log de erro + contador visivel no painel/pulso, e varrer os outros writers de memoria/licao (except: pass / return {} / return 0); lista arquivo:linha vai ao dono ANTES de mexer.
- (b) campo estruturado de evidencia e incerteza no voto: fase A.
- (d) guia unico de opcoes binarias (regras, payout, ponto de equilibrio, velas, padroes, formulas/indicadores) no prompt de todos os agentes: fase A.
- (e) Mamoru (risk_debate) le votos e justificativas dos outros antes de votar, sem veto e sem peso extra; autoridade segue no RiskManager (ordem de 27/11): fase A.
- (f) peso por par = multiplicador 0,5 a 2,0 sobre o peso do agente (regra de 27/11), sem mexer na faixa 0,1 a 1,0 do confidence.py: fase A.

## Decisoes do dono registradas (02/12)
- F3: margem de 1 erro-padrao (decisao de 05:51 EST, delegada pelo dono).
- Flags: se a gravacao de episodio_flags falha, a operacao NAO abre e o motivo e logado; o runner nao cai (decisao de 08:04 EST, delegada pelo dono).

## Pesquisa de projetos abertos: itens (g)-(k) (decisao do dono, 02/12 11:07:49 EST)
Junto da F2/medidor:
- (g) raio-x imutavel por operacao (velas usadas, hora de corte, IDs/horarios de noticias, votos+razoes, payout cotado, resposta Deriv, resultado) + verificador de dado futuro, payout divergente e ordem duplicada.
- (h) versao por operacao (flags, hash do prompt, pesos, code_hash).
- (i) relatorio acerto vs break-even 1/(1+payout) por payout/par/hora, com intervalo de confianca.
Antes do instalador final (tudo offline/replay, nada em sombra no PC):
- (j) replay walk-forward sem vazamento (aprende so do passado, mede em janela futura nao vista, noticia com horario de disponibilidade).
- (k) retreino em blocos cronologicos.
Fora por agora: regime, visao de grafico, simulador fiel, RL.
Wiring, runner e contrato: diff ao dono antes do merge.

## Esclarecimentos do dono (02/12 11:09 e 11:09:46 EST) e correcao do (c) (11:10 EST)
- "Fora por agora" = so as NOVAS ideias da pesquisa: detector de regime separado, leitura visual por imagem, simulador fiel, RL. Itens 14 e 17 das melhorias e o ODT_GRAFICO ja ligado continuam valendo.
- #7 (collector_health) esta feito; a copia duplicada sendo mesclada e limpeza, nota.
- (c), causa: no build instalado (356cad03) a flag ODT_MEMORIA_CONSOLIDADA nao esta no launcher instalado nem no ambiente (busca na arvore da PC, somente leitura); no repo ela liga no perfil (launcher L511) e a agregacao funciona (consolidado_diario devolve 30/11 e 01/12 sobre os registros reais). Falta provar a gravacao por teste com a flag ligada (tests/test_falha_memoria.py, PR #121) e o retorno ao prompt.
- (c), helper unico: log de erro com motivo + contador por writer + alerta quando sobe; sem HALT em memoria/licao (HALT so onde ja e regra: ordem/receipt). Inclui scoreboard (3 pontos de linha corrompida). PR #121; diff ao dono antes do merge (toca caminho de decisao).

## Contratos fixados pelo dono em 02/12 12:26-12:28 EST
- idempotency_key = episodio_id: fica CONTRATO na F4. A juncao do medidor por
  flag (F2) usa order_intents.idempotency_key = episodio_flags.episodio_id; a
  F4 grava as duas chaves iguais (sem isso o medidor por flag nao ve nada).
- Payout: convencao UNICA confirmada no banco real (decisions.payout = retorno
  TOTAL, stake + lucro; ex.: ~1.7-1.9 para stake 1, DEMO). Breakeven =
  stake/payout_total = 1/total, NAO 1/(1+payout). Helper unico em
  engine/storage/medidor_estatistica.py (payout_total/payout_taxa,
  total_de_taxa/taxa_de_total, breakeven); nenhum outro lugar converte.
  Repo mistura as duas convencoes hoje (levantamento arquivo:funcao entregue
  ao dono em 02/12); pontos que decidem entrada so mexem com diff aprovado.

## Decisoes do dono em 02/12 11:17 EST
- #121 (falha de memoria): OK para merge com CI verde + gate nodeid; registra_falha nunca levanta (try interno, teste com logger quebrado).
- Exposicao dos contadores de falha de memoria no cycle-log/pulso/painel vai com a F2.
- (j) e (k) correm em paralelo depois da F2 e nao bloqueiam o #11; precisam estar prontos antes do instalador final.
- Regra de desligar/avisar: o sistema desliga a flag (margem de 1 erro-padrao) e avisa; religar so com OK do dono.
- Medicao de 01/12: 13 de 31 acertos = 42% (nao 1/12), contra breakeven de cerca de 54% com payout de cerca de 85%.
- Item 20 das melhorias (teste A/B em sombra como gate) riscado; o 21 (volatilidade extrema) fica.
- #57: writer votes-utc confirmado no codigo (scripts/aceite_1_live_demo.py:1827 grava votes-utc-<dia>.jsonl; leitor aceita os dois nomes, :1881); testes em #113. No build instalado o arquivo de hoje ainda tem o nome antigo (votes-2026-12-02.jsonl): o writer novo so chega no instalador final.
- Fontes da pesquisa de projetos abertos (relatorio do dono de hoje): TradingAgents, AStockArena (arXiv 2611.00515), Jesse, FreqAI, FinMem.
