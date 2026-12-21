# Mapa de modulos do engine (regra fixa do DONO)


## Classes de modulo (definição registrada)

- A = ativo, alcancavel a partir do runner/news/launcher.
- B = pronto e testado mas ocioso: ativar (ligar no runtime ou no perfil).
- C = duplicata ou morta: aposentar pela regra (canonico claro: reponta importadores e remove; sem canonico claro ou importador de producao sem substituto: NAO remove, reclassifica "nao e duplicata, tem consumidor").
- D = util mas incompleta: precisa de trabalho antes de ativar (vai para o Quadro com o que falta).
- E = ferramenta offline, experimento ou scaffolding que nao e para runtime (scripts, ensaios, harness): fica, documentada como fora do runtime.
- Reconciliacao: o catalogo do bloco 1 (27/11) usou A=bom/ligar, B=duplicata, C=incorporar e aposentar, D=moeda digital, E=ferramenta. Equivalencia: catalogo A -> B (ocioso, ativar); catalogo B -> C; catalogo C -> D (incompleto/incorporar); catalogo D (moeda digital) -> sai com a remocao dessa classe, fora desta escala; catalogo E -> E.

Cada modulo engine/**/*.py tem UMA linha: caminho + o que faz. Gerado da 1a linha da docstring (ou das definicoes publicas quando nao ha). Toda tarefa comeca lendo este mapa e procurando (grep) se a funcao ja existe; melhorar no lugar; arquivo novo so para responsabilidade nova, com entrada aqui no mesmo commit. Checker: scripts/checa_modulos.py (no gate).

Marca `[sem-import]` = sem import alcancavel a partir de aceite_1_live_demo/launcher_demo_continuo/news_runtime_service (analise estatica; ver docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt). Descricoes automaticas: corrigir a linha ao tocar no modulo.

## engine/agents

- `engine/agents/analysis_selection.py`: Contrato de seleção de análise do agente (perfil contract120, desenho dev A).
- `engine/agents/analysts.py`: Analistas numéricos determinísticos em modo sombra.
- `engine/agents/base.py`: Interface de plugins de agentes de IA. Completa: novos agentes implementam AgentPlugin.
- `engine/agents/confidence.py`: Medidor de confiança 0-100% por sinal, auditável, em sombra.
- `engine/agents/confidence_validation.py`: Validação fora da amostra do medidor de confiança.
- `engine/agents/debate_rounds.py`: Debate multi-rodada entre agentes, adaptado do TradingAgents (Apache-2.0).
- `engine/agents/debaters.py`: Agentes de IA que debatem candidatos filtrados.
- `engine/agents/decision_logger.py`: Logger determinístico de decisões — zero chamadas de LLM.
- `engine/agents/directional_adapter.py` [sem-import]: Inert offline fixture adapter. Hashes check identity, not authenticity.
- `engine/agents/directional_contract.py`: Inert directional envelope. BUY=CALL(up),SELL=PUT(down),WAIT deliberate.
- `engine/agents/directional_scoreboard.py` [sem-import]: Pure OFFLINE replay over trusted normalized fixtures, never a provider adapter.
- `engine/agents/directional_selection.py`: Inert OFFLINE selection. Raw records enter the actual V2 validator first.
- `engine/agents/evidence_context.py` [sem-import]: Explicit local research context. Fixed reference allowlist; no provider calls.
- `engine/agents/evidence_scorecard.py`: Scorecard de evidência por agente: estatística determinística, sem IA.
- `engine/agents/fixture_archive.py` [sem-import]: Independent fixture archives only. No sender/outbox, live state or permission.
- `engine/agents/forex_candle_shadow_settlement.py` [sem-import]: Pure candle shadow settlement for forex. No I/O, DB, scheduler, transport, or entry policy.
- `engine/agents/forex_context_roles.py`: Pure optional diagnostic roles: Tokei/Atlas — NEVER call/put. Default production untouched, no I/O.
- `engine/agents/forex_role_pipeline.py`: Adaptador puro opt-in DEMO. Nove votos iguais, sem I/O ou ordens.
- `engine/agents/forex_shadow_baselines.py` [sem-import]: Pure baseline planners for forex shadow mode. No I/O, DB, scheduler, transport, or entry policy.
- `engine/agents/knowledge.py`: Trading-method adaptations, not trained weights.
- `engine/agents/medidor_cota.py`: Medidor local de cota por modelo (so o que este processo enviou; limites diarios informados pelo DONO). {pacote 5, usado por scripts/aceite_1_live_demo.py _FailoverLlmClient}
- `engine/agents/llm.py`: Cliente único para provedores de chat compatíveis com OpenAI.
- `engine/agents/memory.py`: Memória persistente dos agentes: decisões, resultados e lições aprendidas.
- `engine/agents/memory_archive_index.py`: Leitura PAGINADA e bounded do archive mensal (contrato 4f05b8fa); ligado no ciclo noturno (lote C) para construir/verificar o indice do arquivo do mes anterior, leitura paginada segue sem consumidor.
- `engine/agents/memory_capacity.py`: P4: capacidade, backup/restauração testada, arquivo mensal e telemetria; ligado no ciclo noturno (lote C): arquiva o mes UTC anterior completo (copia, raw intacto), mede capacidade/telemetria e recupera o diretorio do arquivo.
- `engine/agents/memory_consolidation.py`: P3: consolidação diária versionada e point-in-time, SEM LLM; ligada de fábrica no ciclo noturno (issue 342), que consolida o dia UTC anterior de todos os escopos do ledger; leitura pelo pacote de contexto; descritiva, nunca gate por taxa de acerto nem entrada de peso.
- `engine/agents/memory_context.py`: P2: MemoryContextBuilder determinístico — pacote de memória por papel.
- `engine/agents/memory_ledger.py`: P1: ledger de memória cumulativa append-only, com lições DEMO por chave determinística.
- `engine/agents/memory_replay.py` [sem-import]: Replay temporal do scorecard sobre a memória (tarefa 139).
- `engine/agents/memory_runtime.py`: Ponte da liquidação DEMO verificada para o ledger; reflexão noturna dos 11 papéis e ciclo noturno completo (issue 342): agenda local entre episódios via launcher, treino do candidato, prova walk-forward contra a versão ativa, troca automática só se melhor pelo critério explícito, pesos do cérebro com piso 0,90, consolidação diária da memória (memory_consolidation) e auditoria append-only no work_root.
- `engine/agents/model_adapter.py`: Adaptador único de modelos reais para os agentes (frente D).
- `engine/agents/model_policy.py`: Política de modelo por papel, com provedor trocável (frente D).
- `engine/agents/paper_reconciler.py`: Reconciliador de decisões paper pelo preço (tarefa 140).
- `engine/agents/pipeline_trace.py` [sem-import]: Pure, bounded, OFFLINE fixture trace. No transport, storage or live gates.
- `engine/agents/prompts.py`: Prompts fixos do debate. Completos: baratos, curtos, saída em formato fixo.
- `engine/agents/research_budget.py` [sem-import]: Deterministic baseline-priority quota ledger.
- `engine/agents/research_observers.py`: Isolated post-baseline research observations. PREPARATORY NOT ACTIVATED.
- `engine/agents/risk_debate.py`: Debate de risco em três perfis (agressivo/conservador/neutro), sombra.
- `engine/agents/scoreboard.py`: Placar dos agentes: peso pelo acerto, medido também por cenário.
- `engine/agents/seletor_sombra.py`: Seletor de analise em SOMBRA (pacote 6, onda 1, opt-in ODT_SELETOR_SOMBRA, default OFF): 1 chamada a cada 5 ciclos ao qwen Groq, so registra a selecao validada, desliga sozinho acima de 70% da cota.
- `engine/agents/speech_balloons.py` [sem-import]: Balões de fala dos agentes ligados em GET /live (lote B). {lote B: GET /live em engine/api/main.py monta speech_balloons dos votos reais da ultima decisao (verbatim, placeholder marcado sem rationale), campo aditivo sem alterar for/against; segue na lista sem-import porque as raizes do checa_modulos nao incluem o painel}
- `engine/agents/synthesis.py`: Agente de síntese que fecha o debate em modo sombra.
- `engine/agents/team.py`: Montagem do time de agentes do debate.
- `engine/agents/timemachine.py`: Simulação determinística de retornos recentes em modo sombra.

## engine/api

- `engine/api/atualizacao.py` [sem-import]: Atualizacao 1 clique pelo painel: GET /config/atualizacao/status montado sempre por painel_readonly.create_app (le work/update-disponivel.json, so declara disponivel com versoes validas e nova maior); POST /config/atualizacao/instalar so por config_local.add_rotas (OMNIDAYT_CONFIG_LOCAL=1 e bind loopback), corpo exatamente {confirmar: true}, layout instalado provado e comando fixo pythonw updater.py --modo zip (mesmo da bandeja/atalho); quem baixa e verifica sha256 e o updater existente. Nunca toca em ordem nem modo DEMO/REAL.
- `engine/api/config_local.py` [sem-import]: v22x35.1 (dono): Configuracao Inicial do app local - {classe A, reclassificado 28/11: alcancavel de engine/api/painel_readonly.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/api/primeiro_uso.py` [sem-import]: Primeiro uso visivel: GET /config/primeiro-uso/status montado sempre por painel_readonly.create_app (sem OMNIDAYT_CONFIG_LOCAL), alimentando o aviso de primeira vez da tela principal (mostrar_assistente ate concluir, rota /config, modo padrao DEMO); escritas /config/primeiro-uso/{teste-restore,termos,diagnostico-offline} seguem por config_local.add_rotas, so com OMNIDAYT_CONFIG_LOCAL=1 e bind loopback. Teste de restore com amostra sintetica em pasta temporaria isolada; marca backup_recovery ok so se a copia restaurada for identica; termos so com aceito exatamente true. Lote A: as provas delegam ao engine/ops/first_use_flow.py e o diagnostico-offline roda engine/ops/setup_checks.py (sinal local nunca vira ok nem rebaixa etapa provada). Nunca toca dados ativos nem ordem/REAL.
- `engine/api/continuo_readonly.py` [sem-import]: Rotas SOMENTE-LEITURA do runner CONTINUO (Driver 06:47, opcao B). {classe A, reclassificado 28/11: alcancavel de engine/api/painel_readonly.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/api/forex_readonly.py` [sem-import]: Loopback display API only. No app controller, broker, migrations or writers. {bloco2 classe E, proposta 28/11: display loopback para ensaio; fica fora do runtime}
- `engine/api/main.py` [sem-import]: API leve do painel, com consultas diretas ao SQLite. {classe A, reclassificado 28/11 (HIP confirmado por leitura): importado por engine/api/private_server.py e engine/api/painel_readonly.py}
- `engine/api/painel_estatico.py` [sem-import]: Painel estatico + rotas /api/* servidos pela propria FastAPI (f9s). {classe A, reclassificado 28/11: alcancavel de engine/api/painel_readonly.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/api/painel_readonly.py` [sem-import]: API SOMENTE-LEITURA do painel para ensaios (Driver 05:12, bloqueio 2). {bloco2 classe E, proposta 28/11: API readonly para ensaios do painel; fora do runtime}
- `engine/api/painel_readonly_main.py` [sem-import]: Ponto de entrada da API readonly do painel sob pythonw (Driver 05:53, {bloco2 classe E, proposta 28/11: ponto de entrada pythonw do readonly; fora do runtime}
- `engine/api/private_server.py` [sem-import]: Private dashboard entry point. Importing never starts the engine or collector. {bloco2 classe E, proposta 28/11: entrada de dashboard privado; nao liga motor}

## engine/application

- `engine/application/composer.py` [sem-import]: Partida do composer de producao em modo DEMO. SEM Deriv, SEM rede, SEM ordens. {bloco2 classe D, proposta 28/11: composer DEMO offline (lifecycle); falta fiacao ao runner antes de ativar [HIP]}
- `engine/application/drive_oauth.py` [sem-import]: Autorizacao OAuth do Google Drive (backup criptografado). {classe A, reclassificado 28/11: alcancavel de scripts/run_backup_daily.py, scripts/run_backup.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/application/forex_collection_materializer.py` [sem-import]: Observed directional collection -> existing signal/decision/journal, NO_BUY. {bloco2 classe E, proposta 28/11: materializa coleta NO_BUY para ensaio; fora do runtime}
- `engine/application/forex_cure_session.py`: Sessao isolada e limitada para consultas de cura Forex (DEMO, so leitura, conecta em fundo).
- `engine/application/forex_decision_evidence.py`: Preparatory evidence binding only. No client, reservation or execution grant.
- `engine/application/forex_decision_quote.py`: Inert first bridge cut: exact persisted decision -> read-only quote only.
- `engine/application/forex_dedicated_demo_session.py` [sem-import]: Pin explícito de sessão DEMO dedicada para Deriv. {bloco2 classe E, proposta 28/11: pin de sessao DEMO dos aceites 2/3; harness}
- `engine/application/forex_demo_anti_overfitting.py`: Offline anti-overfitting validation; OFF by default; walk-forward with real payout; PBO and deflated Sharpe; seal 'not_trustworthy' on any d {classe A 28/11: consumido por _wrap_numeric_learning e pelo relay atras de ODT_ANTI_OVERFIT (OFF por padrao, so por ordem apos o DRY); antes B, proposta: validacao anti-overfitting OFF por padrao; ativar no perfil quando ordenado}
- `engine/application/forex_demo_buy_flag.py` [sem-import]: Flag de compra DEMO explícita, OFF por padrão; NÃO é autorização de compra, {bloco2 classe E, proposta 28/11: flag explicita OFF dos aceites; nao e autorizacao de compra}
- `engine/application/forex_demo_dispatch_kernel.py`: Default-OFF dedicated DEMO dispatch kernel, not a connected session or grant.
- `engine/application/forex_demo_dispatch_ledger.py`: Offline F16 transitions for a future DEMO dispatcher, not transport/authority.
- `engine/application/forex_demo_monitor_collectors.py` [sem-import]: Coletores do monitor aceite 5 (DEMO): backend /proc (Linux) e backend ctypes (Windows); stdlib puro, sem rede; mesma interface; sem segredos {bloco2 classe E, proposta 28/11: coletores do monitor aceite 5; ferramenta}
- `engine/application/forex_demo_owner_stop.py`: Opt-in owner-loop STOP command for a future dedicated DEMO UI/session.
- `engine/application/forex_demo_refusal_log.py`: offline DEMO refusal log; OFF by default; fixed reason codes only; per-reason summary; no IO unless persist_directory opt-in, no secrets, no
- `engine/application/forex_demo_relay.py`: v22x4 (dono aprovado (a); projeto Supabase NOVO, relay do status DEMO. Ciclo noturno (#342 motor / #349 painel): publica as chaves aditivas cerebro_versao/cerebro_prova/cerebro_troca lidas de cerebro_nocturno.json no work_root e validadas por memory_runtime.build_nightly_contract; sem registro valido de versao as tres chaves sao omitidas (painel oculto, decisao do dono); depois troca nunca null, ultima_troca omitida sem historico).
- `engine/application/forex_demo_reservation.py`: Default-OFF local intent reservation rehearsal, not an execution bridge.
- `engine/application/forex_demo_stake_spin.py`: Contador persistido de recusas consecutivas de stake do DEMO; a 3a grava HALT_SISTEMA no formato do launcher; zera so em ciclo bom; fora do REAL.
- `engine/application/forex_demo_stop_bridge.py`: Ponte dedicada UI v7 -> DemoOwnerStop; OFF por padrao; sem servidor HTTP/IPC proprio; autenticacao UI->dono NAO resolvida (loopback apenas);
- `engine/application/forex_demo_stop_server.py`: Dedicated DEMO stop server; OFF by default; loopback only; UI->owner authentication NOT solved (loopback only); never alters legacy routes; 
- `engine/application/forex_demo_side_projection.py`: Captura recibos novos de Forex DEMO sob opt-in e projeta a prova do lado apos liquidacao POC verificada; nao altera compra nem liquidacao.
- `engine/application/forex_demo_terminal.py`: Explicit atomic DEMO terminal application, no network or auto-retry.
- `engine/application/forex_observed_cycle.py` [sem-import]: Persistent NO_BUY cycle observations. No host hook or execution eligibility. {bloco2 classe E, proposta 28/11: ciclo NO_BUY observado; ensaio}
- `engine/application/forex_settle_trio.py`: Canonical settlement evidence shared by recovery paths.
- `engine/application/forex_settlement_cure.py`: Consulta POC e cura sincronizada (run_cure, CureRunner); recebe a sessao da cura, nunca a de compra.
- `engine/application/forex_settlement_heal.py`: Cura offline e injetavel de settlements incompletos; nunca acessa rede.
- `engine/application/omni_app_bootstrap.py` [sem-import]: v22x35.1 (dono, opcao a): bootstrap do app INSTALADO na {classe A, reclassificado 28/11: usado pelo instalador atual (ops/painel/omni-tray.ps1 linha 54 roda python -m engine.application.omni_app_bootstrap --install-dir); o grafo de imports nao via essa entrada}
- `engine/application/session_binding.py` [sem-import]: Validacao de CONSISTENCIA/SCHEMA do binding de sessao (preparatorio, puro, sem rede). {bloco2 classe D, proposta 28/11: validacao de binding preparatoria; falta o consumidor real (buy_port prototipo)}
- `engine/application/sources_runner.py` [sem-import]: Runner READ-ONLY do fluxo de fontes pos-corte (ticks publicos -> writer -> velas locais). Sem Executor, {classe A 28/11: consumido por _wrap_numeric_learning e pelo relay atras de ODT_ANTI_OVERFIT (OFF por padrao, so por ordem apos o DRY); antes B, proposta: runner read-only do fluxo de fontes pos-corte; candidato a ativar [HIP]}
- `engine/application/windows_credential.py` [sem-import]: v22x351 (Driver 23/11 achado 2): Credential Manager do Windows via {classe A, reclassificado 28/11: alcancavel de scripts/run_backup_daily.py, scripts/run_backup.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}

## engine/backtest

- `engine/backtest/backtest_m15.py`: Backtest M15 somente leitura (item 6, decisão registrada).
- `engine/backtest/capture_confidence.py` [sem-import]: Avaliação causal e offline da confiança sobre candles capturados. {bloco2 classe E, proposta 28/11: avaliacao offline; ferramenta}
- `engine/backtest/collector_sqlite_harness.py` [sem-import]: Bounded read-only candle proxy replay; not a demo contract settlement. {bloco2 classe E, proposta 28/11: harness de replay; ferramenta}
- `engine/backtest/job.py`: Job do backtest sob demanda (botao 'Rodar backtest'). Processo
- `engine/backtest/paper_rise_fall.py` [sem-import]: Offline-only semantic Rise/Fall paper ledger. No API, orders or calibration. {bloco2 classe E, proposta 28/11: ledger paper offline; ferramenta}
- `engine/backtest/payout_map.py`: Mapa de payout por par para o backtest (so leitura).
- `engine/backtest/runner.py` [sem-import]: Backtest OHLC com atraso de execução e custos simulados. {bloco2 classe E, proposta 28/11: backtest OHLC offline; ferramenta}
- `engine/backtest/team_comparison.py` [sem-import]: Backtest offline comparativo entre o debate antigo e o time completo. {bloco2 classe E, proposta 28/11: comparativo offline do debate antigo; ferramenta}

## engine/bridge

- `engine/bridge/agent_view.py` [sem-import]: Pure versioned nine-agent view, PREPARATORY NOT WIRED. {bloco2 classe D, proposta 28/11: visao de 9 agentes PREPARATORIA nao ligada; falta fiacao na telemetria}
- `engine/bridge/authenticated_ingress.py` [sem-import]: Preparatory LOCAL authentication adapter. No HTTP service/relay/domain effects. {bloco2 classe D, proposta 28/11: autenticacao local preparatoria; falta relay hospedado}
- `engine/bridge/contract.py`: Contrato da ponte PC-nuvem-celular (frente F, v1). Módulo PURO: sem sockets,
- `engine/bridge/deadline_transport.py` [sem-import]: Prepared-worker response deadline experiment. PREPARATORY, NOT WIRED. Ao ligar: prepare_wait_s por SO (spawn no Windows levou 3.5s, default 3.0 falha; 10s no nt), no mesmo commit. {bloco2 classe E, proposta 28/11: experimento de deadline (confirmado pelo Driver: 17 testes); fora do runtime}
- `engine/bridge/https_transport.py` [sem-import]: Transporte HTTPS para PollClient (fetch/post_acks) e envio de lote (batch). {bloco2 classe D, proposta 28/11: transporte HTTPS do PollClient; falta o lado nuvem}
- `engine/bridge/integration.py`: Fiação da ponte ao motor (frente F, patch 2). Módulo PURO, sem rede e sem
- `engine/bridge/nonce_store.py` [sem-import]: Preparatory local SQLite replay ledger, NOT WIRED and not a hosted relay. {bloco2 classe D, proposta 28/11: ledger de replay local preparatorio; falta relay}
- `engine/bridge/odt_logger.py`: sem docstring; define: log_erro
- `engine/bridge/pairing.py` [sem-import]: Pareamento presencial da ponte PC-nuvem (frente F) - lado PC, PURO. {bloco2 classe D, proposta 28/11: pareamento presencial lado PC; falta o lado nuvem/UI}
- `engine/bridge/panel_display_age.py` [sem-import]: Pure OFFLINE fixture-bounded display projection. Never telemetry or authority. {bloco2 classe E, proposta 28/11: projecao de fixture; harness}
- `engine/bridge/panel_receiver_fixture.py` [sem-import]: Pure receiver HARNESS state, not durable replay protection or authentication. {bloco2 classe E, proposta 28/11: harness de receptor; nao e replay duravel}
- `engine/bridge/panel_snapshot.py` [sem-import]: Versioned panel composition, PREPARATORY NOT WIRED. {bloco2 classe D, proposta 28/11: composicao versionada preparatoria; falta fiacao}
- `engine/bridge/pc_cloud_bridge.py`: Ponte PC-nuvem (B3, rev. dev): fila autenticada, replay idempotente
- `engine/bridge/poller.py`: Cliente de polling do PC (frente F, patch 3). Só conexão de SAÍDA: o PC
- `engine/bridge/relay_ref.py` [sem-import]: Relay de REFERÊNCIA em memória (frente F, patch 5). Só para testes e para {bloco2 classe E, proposta 28/11: relay de referencia em memoria, so testes}
- `engine/bridge/snapshot_producer.py` [sem-import]: Offline v4 snapshot builder. PREPARATORY NOT WIRED. {bloco2 classe D, proposta 28/11: builder de snapshot v4 preparatorio; falta fiacao}
- `engine/bridge/telemetry.py` [sem-import]: Contrato de telemetria PC->nuvem para o painel (frente F, patch 4). {classe A, reclassificado 28/11 (HIP confirmado por leitura): importado por engine/bridge/panel_snapshot.py}
- `engine/bridge/wiring.py`: Montagem do lado PC da ponte (integração dos patches F2 e F6). Módulo

## engine/data

- `engine/data/agent_learning.py`: v22x36f (decisão registrada): aprendizado dos agentes JA, aditivo.
- `engine/storage/streak_stake.py`: Item 15 (ordem registrada 03/12): redutor de stake por streak de perdas (3+ perdas consecutivas DEMO = metade do stake ate a ULTIMA de 1h/5 edges, nunca aumenta, piso US$0,35; journal de->para; flag ODT_FLAG_STREAK_STAKE default DESLIGADA, excecao em FLAGS_OPT_IN_NOTAS; DEMO only; fail-closed = base inalterado). {classe A: importada pelo runner no ciclo}
- `engine/storage/exposicao_moeda.py`: Item 16 (ordem registrada 03/12): exposicao por moeda com direcao (par = +base/-cotada, CALL mantem, PUT inverte; recusa o mesmo sinal numa moeda ja exposta; bloqueio total; fail-closed; vale em qualquer modo; flag ODT_FLAG_EXPOSICAO_MOEDA default DESLIGADA, excecao em FLAGS_OPT_IN_NOTAS). {classe A: importada pelo runner antes da reserva}
- `engine/data/dolar_contexto_medicao.py`: Item 18 (ordem registrada 03/12): medicao pura da forca do dolar (USD do provider + dolar amplo do Fed, serie FRED DTWEXBGS diaria via cache stooq_fng - NAO e o DXY; rotulo dolar_amplo_fed, com fonte e idade_s). So journal/audit/exibicao, zero voto; ligada por padrao, flag ODT_DOLAR_AMPLO_MEDICAO desliga (invalido = ligado + erro logado, excecao em FLAGS_OPT_IN_NOTAS). {classe A: importada pelo runner no ciclo}
- `engine/data/agent_selection_runtime.py` [sem-import]: Runtime de seleção de análise pelo agente (contract120, frente D).
- `engine/data/analysis_receipt.py` [sem-import]: Recibo auditável da seleção de análise do agente (contract120, frente D).
- `engine/data/backfill.py` [sem-import]: Baixa histórico de candles da Deriv para o banco local.
- `engine/data/backoff_429.py`: Backoff exponencial com jitter para 429 (GDELT): 1 pedido por janela, estado so apos o primeiro 429, linha de saude 'limitado' (assistente 30/11 BRT).
- `engine/data/base_study.py`: Estudo de base sobre historico longo M15 (DONO,
- `engine/data/bea_calendar.py`: Offline BEA Release Schedule parser.
- `engine/data/candle_import.py` [sem-import]: Strict, read-only import of portable collector OHLC captures.
- `engine/data/candle_ticks_sombra.py`: Candle de 1 min montado dos ticks em modo SOMBRA (ODT_CANDLE_TICKS): so grava local vs API, nunca decide (assistente 30/11).
- `engine/data/cftc_legacy_transform.py` [sem-import]: CFTC Legacy Futures Only transformer — OFFLINE ONLY.
- `engine/data/context_runtime.py`: Optional context collectors. No network unless sources are explicitly enabled.
- `engine/data/coverage_catalog.py` [sem-import]: Catálogo de cobertura: snapshots as-of append-only (frente D, v3).
- `engine/data/currency_strength.py`: Forca por moeda (v22x36f item 7, decisão registrada): Atlas deixa de ser so
- `engine/data/current_public_contract.py`: Pure reresponse boundary for the current public Options market API.
- `engine/data/current_public_stream.py`: Bounded offline R_100 stream state. No sockets, disk writes, orders or timers.
- `engine/data/deriv_client.py`: Cliente assíncrono mínimo para o WebSocket da Deriv.
- `engine/data/deriv_demo_common.py`: Pure validators reused from host demo_common sanitized 20/11 source.
- `engine/data/deriv_demo_readonly.py`: DEMO-only read-only adaptation of host Session, not a new auth protocol.
- `engine/data/deriv_demo_purchased_side.py`: Valida a prova do lado comprado a partir de recibo e POC da mesma conta DEMO, contrato e transacao; sem inferencia.
- `engine/data/deriv_demo_purchased_side_store.py`: Persiste prova aditiva de lado com replay idempotente; aviso sem dados do recibo.
- `engine/data/deriv_demo_reconciliation.py`: Strict parsers for host new-API response shapes. No transport or writes.
- `engine/data/deriv_demo_write_boundary.py`: Version-bound STOP/write experiment. NOT wired to Session, host or buy.
- `engine/data/deriv_janela_oferta.py`: Janela diaria de oferta Deriv (hotfix 5, Driver 16:31 provado): forex <5h bloqueado 21:00:00-23:59:59 UTC todo dia. Regra derivada deterministica, pura, sem IO; epoch invalido = ValueError (fail-closed).
- `engine/data/dtrader_capture.py` [sem-import]: Date+Time OHLC capture audit. Never guess market, timezone or final candle.
- `engine/data/economic_calendar.py`: Coletor interno do espelho semanal do calendário ForexFactory + parser ECB Statistical Calendar + parser FOMC Calendar.
- `engine/data/evidence_contract.py`: Canonical local evidence gate. No fetch, provider execution or authority grants.
- `engine/data/extra_data_adapters.py` [sem-import]: Bounded typed public-data adapters, disabled until host explicitly selects.
- `engine/data/falha_memoria.py`: Falha de writer/leitor de memoria e licao: log de erro com motivo + contador por writer (alerta quando sobe); sem HALT; fail-open preservado.
- `engine/data/fed_demo_window.py`: Offline DEMO helper for Fed statement window evaluation.
- `engine/data/fed_policy.py`: FOMC statement time policy — pure function, no I/O.
- `engine/data/ff_calendar.py`: Calendário FF: contexto DEMO, atualização explícita e fallback auditável.
- `engine/data/fontes_trilhob.py` [sem-import]: Trilho B2: parser puro da fonte publica CBOE VIX. PREPARADO, NAO
- `engine/data/forbidden_origin.py`: Origens CORTADAS do Omni Day Trade (decisão registrada).
- `engine/data/forex_context_role_provider.py`: Provider explícito DEMO, sem scheduler: FF limita HTTP a uma tentativa/hora.
- `engine/data/forex_news_capture_audit.py` [sem-import]: Recheck existing local news evidence for NO_BUY capture, never trading grants.
- `engine/data/forex_observed_calendar.py` [sem-import]: Local calendar ingress receipt, NO_BUY. Uses FF runtime refresh/cache rules.
- `engine/data/forex_observed_context.py` [sem-import]: Explicit NO_BUY packet source composition, no transport or source grant.
- `engine/data/forex_observed_feed.py` [sem-import]: NO_BUY feed observer. Preserves ingress clocks, not broker authenticity.
- `engine/data/forex_observed_usd.py` [sem-import]: Local five-pair USD PROXY input observer, NO_BUY and no network provider.
- `engine/data/forex_pair_ranking.py`: v22x36f (item 6, aprovadregistro+ formula 12:40):
- `engine/data/forex_prepared_context.py` [sem-import]: Host-injected source refresh. No new cache, scheduler, or order authority.
- `engine/data/forex_proposal.py`: Forex proposal adapter for Deriv demo. Proposal-only, no buy, no auth secrets.
- `engine/data/forex_proposal_transport.py` [sem-import]: Read-only demo proposal transport for Deriv forex.
- `engine/data/forex_public_catalog_process.py` [sem-import]: One-shot catalog process owner. Offline tests only until separately released.
- `engine/data/forex_public_catalog_receipt.py` [sem-import]: Pure OFFLINE_TEST_BYTES receipt. No transport, source freshness or account authority.
- `engine/data/forex_public_feed.py`: Pure bounded forex feed. No transport, orders, scheduler, or auth.
- `engine/data/trading_times_check.py`: Confere 1x/h (opt-in ODT_TRADING_TIMES_CHECK) a tabela de janela com o trading_times publico da Deriv; so le e marca saude; nunca muda a janela do motor.
- `engine/data/cot_semanal.py` [sem-import]: COT semanal CFTC (deafut.txt, 8 contratos, net nao-comercial e variacao), published_at por calendario oficial x Last-Modified, validade 8 dias, saude 'cot'; so informativo. Responsabilidade nova: o cftc_legacy_transform e offline e o forex_sentiment e shadow.
- `engine/data/forex_sentiment.py`: Forex sentiment parsers (FXNewsBias JSON + CFTC COT CSV) - OFFLINE ONLY, SHADOW MODE.
- `engine/data/forex_sessions.py`: Convenção de sessões de forex (não horários oficiais de mercado/broker).
- `engine/data/forex_universe_20261112.py`: Universo forex real derivado do recibo público autorizado de 12/11 10:48.
- `engine/data/forex_universe_contract.py` [sem-import]: Inert bounded parser for CURRENT Deriv public active_symbols schema.
- `engine/data/fxnewsbias_fetch.py`: Fetcher do FXNewsBias (decisão registrada).
- `engine/data/gdelt_doc.py`: GDELT DOC 2.0 API client for news context queries (Forex/macroeconomics).
- `engine/data/gdelt_events.py`: GDELT Events/GKG client via lastupdate (15-min cycle).
- `engine/data/history_normalization.py` [sem-import]: Read-only CSV OHLC normalization. Schema is explicit, never guessed as DTrader.
- `engine/data/history_repository.py`: Repositório histórico somente leitura (perfil contract120, desenho dev A).
- `engine/data/local_source_context.py`: Read local collected news for existing agent context, never fetch a website.
- `engine/data/macro_collector.py` [sem-import]: Coletores macro read-only: BCB SGS, IBGE SIDRA, BLS v1.
- `engine/data/macro_oficial_fetch.py`: Coleta leve BLS + Eurostat 1x/dia, cache local, fail-closed, fora da decisao; atras de ODT_MACRO_OFICIAL_FETCH no servico de noticias (assistente 30/11 BRT).
- `engine/data/market_domain.py`: Market domain enumeration (single value BINARY, Deriv).
- `engine/data/myfxbook_sentiment.py`: Myfxbook Community Outlook adapter - OFFLINE ONLY, OFF by default.
- `engine/data/news.py`: Calendário econômico e notícias RSS para contexto dos agentes.
- `engine/data/news_oneline.py`: Formatador determinístico de notícias: uma linha por item, com timestamp.
- `engine/data/news_sentiment.py`: Coleta RSS e calcula sentimento determinístico para títulos de notícias.
- `engine/data/numeric_learning.py`: Aprendizado de parametros dos agentes NUMERICOS (v22x36f etapa 7,
- `engine/data/official_calendar_cache.py`: sem docstring; define: OfficialCalendarCache
- `engine/data/official_calendar_gate.py`: Official calendar demo gate — pure evaluation function.
  Ligado no runner (guard de entrada via official_gate_from_context; calendario ECB/FOMC/BEA do OfficialCalendarRuntime, TTL 1h).
- `engine/data/official_calendar_normalize.py`: Normalize official calendar events from ECB, FOMC, BEA parsers to canonical form.
- `engine/data/official_calendar_runtime.py`: Official Calendar Runtime - fetches and parses official economic calendars.
- `engine/data/pair_memory.py`: Memoria compartilhada entre pares (v22s3).
- `engine/data/payout_rodizio.py`: v22x37zz28: estado puro do rodizio de sonda de payout (sem rede).
- `engine/data/provider_budget.py`: Durable offline attempt budget. No requests, reset, refund or pruning API.
- `engine/data/public_research_contract.py` [sem-import]: Prepared larger public-history contract. Pure parsing, no activation. [Catalogo bloco 1 marca B sem "duplica X" (sem canonico nomeado): nao removo por regra. Consumidor: tests/test_140. Fica (reclassificado 28/11, regra decisão registrada).]
- `engine/data/rate_calendars.py` [sem-import]: Official policy calendars, date-level research context, never precise blackout. [NAO e duplicata de economic_calendar: o Copom (BCB) so existe aqui e o canonico nao o cobre; consumidor: scripts/normalize_rate_calendar.py + tests/test_145. Fica (reclassificado 28/11, regra decisão registrada).]
- `engine/data/rss_connector.py`: Parser RSS 2.0/RDF/Atom das fontes aprovadas gratuitas (sem chave), ligado como parser unico do NewsRuntime; poller proprio segue disponivel.
- `engine/data/rss_fixtures.py` [sem-import]: Fixtures for RSS engine tests - NO REAL DATA, offline XML only. [Catalogo bloco 1 marca B sem canonico (so "mover para tests"); 3 testes antigos importam (test_w3_rss, test_w3_integration_collector e _portavel). Fica (reclassificado 28/11, regra decisão registrada).]
- `engine/data/saude_fontes.py`: Painel de saude das fontes de dados (decisão registrada).
- `engine/data/saude_linhas_fontes.py`: Linhas de saude proprias por fonte (BLS, Eurostat, FRED reserva, Myfxbook contexto, Nasdaq, DAX, BOC, SNB, BOJ, RBA, RBNZ); so leitura, fail-closed, atras de ODT_SAUDE_LINHAS (OFF por padrao; assistente 30/11 BRT).
- `engine/data/selection_decision_artifact.py` [sem-import]: Artefato de decisão/comparação entre seleções (frente D, v4).
- `engine/data/selection_indicators.py` [sem-import]: Indicadores sobre páginas servidas pelo runtime de seleção (frente D, v3).
- `engine/data/selection_receipt_store.py` [sem-import]: Hook P1 TRANSACIONAL para o recibo de seleção (preparatório, offline).
- `engine/data/source_registry.py`: Registry of data sources with terms status and enabled defaults.
- `engine/data/stake_json.py`: Fonte unica do JSON canonico do stake: int quando inteiro (1, nunca 1.0), float caso contrario.
- `engine/data/stooq_fng.py`: v22x36f Stooq/F&G (DONO, fila; ordem assistente):
- `engine/data/stream/core.py`: Núcleo do stream público: registry de assinaturas, validação de entrada
- `engine/data/stream/data.py`: Dados do stream: writer SQLite em lote (contagem OU prazo), agregador
- `engine/data/stream/gaps.py`: Ledger durável de lacunas do stream público (spec §6).
- `engine/data/stream/supervisor.py`: Supervisor do stream público: UM socket multiplexado, UM leitor, fases
- `engine/data/stream/wiring.py`: Ligação do stream público 24/7 ao motor (_serve).
- `engine/data/tick_recorder.py` [sem-import]: Coleta contínua de ticks e persistência no SQLite.
- `engine/data/usd_proxy.py`: sem docstring; define: usd_proxy_context
- `engine/data/w3_selection_audit.py` [sem-import]: Auditoria de seleção wave3 - wrapper puro sobre select_instrument com reason detalhado.
- `engine/data/w3_selector.py`: Seletor wave3 (multi-ativo) — escolhe instrumento e gera instrument_scope + selection_digest.

## engine/deriv

- `engine/deriv/reconexao.py`: Política de reconexão com backoff exponencial + jitter e estado persistido.

## engine/execution

- `engine/execution/buy_latch.py`: Latch DURAVEL do BuyPort (delta 47, OFFLINE, nao ligado a nada). Tabela versionada no MESMO DB das intents.
- `engine/execution/buy_port.py` [sem-import]: PROTOTIPO OFFLINE da BuyPort (delta 41). NAO esta ligada ao Executor, ao Orchestrator nem a nenhum client real. {bloco2 classe E, proposta 28/11: PROTOTIPO OFFLINE da BuyPort; nao ligada ao Executor (REAL so por clique humano)}
- `engine/execution/executor.py`: Execução e reconciliação de contratos exclusivamente na conta demo.
- `engine/execution/intent_guard.py` [sem-import]: PROTOTIPO OFFLINE do guard do DB da intent (lote 2). Registro tecnico; aprovacao vive nas mensagens do revisor. {bloco2 classe E, proposta 28/11: prototipo offline do guard de intent; registro tecnico}
- `engine/execution/open_prepare.py` [sem-import]: PROPOSTA offline (lote 2, fases async): PREPARADOR fora do owner. Registro tecnico; aprovacao vive nas mensagens do revisor. {bloco2 classe E, proposta 28/11: proposta offline (lote 2); registro tecnico}
- `engine/execution/order_reconcile.py` [sem-import]: Classificador DIAGNOSTICO de ordens pos-crash: contratos ABERTOS no broker x {bloco2 classe D, proposta 28/11: classificador diagnostico pos-crash; util, falta ligar ao runner}
- `engine/execution/readonly_adapter.py`: Adapter READ-ONLY de recuperacao (delta 45 B). OFFLINE, nao ligado a nada.
- `engine/execution/startup_read.py` [sem-import]: PROPOSTA offline (lote 2): OP_STARTUP_READ ISOLADA. Registro tecnico; aprovacao vive nas mensagens do revisor. {bloco2 classe E, proposta 28/11: proposta offline OP_STARTUP_READ; registro tecnico}

## engine/jobs

- `engine/jobs/backup.py` [sem-import]: Job de backup/exportação do banco SQLite. Completo: função pura + CLI.
- `engine/jobs/demo_execution_harness.py`: Offline-only DEMO execution harness using injected fixture clients.
- `engine/jobs/ecosystem_health.py` [sem-import]: Local evidence-only readiness. No source calls, model starts or orders.
- `engine/jobs/fixture_execution_report.py` [sem-import]: Read-only reporting of T234 synthetic lifecycle evidence, never actual P&L.
- `engine/jobs/forex_context_demo.py` [sem-import]: Explicit finite DEMO/NO_BUY composition. No clients, keys, scheduler or service.
- `engine/jobs/forex_demo_host.py` [sem-import]: Finite isolated DEMO analysis host. No transport or order implementation. [NAO e duplicata removivel: importador de producao em engine/jobs/forex_public_smoke.py e forex_context_demo.py, sem substituto. Fica (reclassificado 28/11, regra decisão registrada).]
- `engine/jobs/forex_public_smoke.py` [sem-import]: Bounded tokenless public smoke. Caller supplies transport. Never an order host.
- `engine/jobs/forex_shadow_queue.py` [sem-import]: Durable SQLite queue for forex candle shadow settlements. No I/O, network, or orders.
- `engine/jobs/hunter_shadow_rehearsal.py` [sem-import]: Ensaio finito offline do caçador em sombra (fase 0) — v2. [NAO e duplicata removivel: importador de producao em engine/ops/buy_sentinel.py, sem substituto. Fica (reclassificado 28/11, regra decisão registrada).]
- `engine/jobs/local_ecosystem_cycle.py` [sem-import]: Finite local collector/queue/context composition. No built-in network or orders.
- `engine/jobs/macro_runtime.py` [sem-import]: Bounded public BCB/Selic research collector. No signals, models or orders.
- `engine/jobs/metric_context_cycle.py` [sem-import]: Ciclo de contexto de métricas (preparação da trilha paper/motor): drena a
- `engine/jobs/news_runtime.py`: Independent, bounded RSS runtime. Approved sources only; no trades or models.
- `engine/jobs/paper_calibration_cycle.py` [sem-import]: Ciclo de calibração paper: decisão -> resultado proxy -> calibração medida.
- `engine/jobs/paper_cycle.py`: Ciclo paper por preço (tarefa 141): decisão simulada -> reconciliação -> memória/placar.
- `engine/jobs/retencao.py` [sem-import]: Retenção de dados: apaga ticks antigos. Completo: sem dependências externas.
- `engine/jobs/rss_continuous.py` [sem-import]: Runner contínuo de RSS: encadeia rodadas limitadas do NewsRuntime até parada. [NAO e duplicata comprovada: o canonico do catalogo (news_runtime_service) nao existe no repo; news_runtime.py faz 1 rodada e nao tem ledger de rodadas, recovery, backoff nem stop-file, que so este modulo tem (docs/frente-C-rss-continuo.md). Consumidor: tests/test_C2 e rss_recovery (contrato). Fica (reclassificado 28/11, regra decisão registrada).]
- `engine/jobs/rss_recovery.py`: Recuperação local da ingestão RSS: classificação de crash, quarentena e retenção.
- `engine/jobs/source_context_cycle.py`: Finite local-news consumer: real shadow analyst, no orders or external calls.

## engine/launcher

- `engine/launcher/__main__.py` [sem-import]: Ponto de entrada manual: python -m engine.launcher --data-dir PASTA. {bloco2 classe E, proposta 28/11: entrada manual do launcher; ferramenta}
- `engine/launcher/controller.py` [sem-import]: Controle do launcher: lógica pura e testável, sem GUI e sem rede. {classe A, reclassificado 28/11: alcancavel de engine/launcher/__main__.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/launcher/win_api.py`: ctypes ABI declarations; kernel32() = kernel32 privado com ABI correta (usado por launcher/__main__ e controller, que sobem via -m, por isso segue na lista sem-import da AST). tray_dlls() = user32/kernel32/shell32 privados com configure_tray aplicado (usado por win_tray). {classe A, reclassificado 28/11: alcancavel de engine/launcher/__main__.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/launcher/win_tray.py` [sem-import]: Bandeja do Windows via ctypes (stdlib; sem dependência nova). NÃO TESTADO em Windows. {bloco2 classe D, proposta 28/11: bandeja Windows sem testes; precisa teste antes de ativar}

## engine/ops

- `engine/ops/backup.py` [sem-import]: B4: backup criptografado AEAD com restore verificado. PREPARADO, NÃO {classe A, reclassificado 28/11 (HIP confirmado por leitura): importado por backup_rotacao, backup_fontes, setup_checks, scripts/run_backup e scripts/backup_teste_restauracao; unificar com jobs/backup fica para a remocao futura de jobs/backup}
- `engine/ops/backup_drive.py` [sem-import]: Upload do backup criptografado para o Google Drive via API. {classe A, reclassificado 28/11: alcancavel de scripts/run_backup_daily.py, scripts/run_backup.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/ops/backup_durable.py`: Publicação de backup com término abrupto de processo em mente (frente F, {classe A, reclassificado 28/11: alcancavel de scripts/run_backup_daily.py, scripts/run_backup.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}; alcancavel das raizes via memory_capacity no ciclo noturno (lote C)
- `engine/ops/backup_fontes.py` [sem-import]: Fontes de aprendizado e historico para o backup cifrado (v22x37u). {classe A, reclassificado 28/11: alcancavel de scripts/run_backup_daily.py, scripts/run_backup.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/ops/backup_retention.py` [sem-import]: Retenção do backup: diário, mantém os últimos 30 dias. {classe A, reclassificado 28/11 (HIP confirmado por leitura): importado por scripts/run_backup_daily.py (canonico) e backup_rotacao; retencao em modo relatorio}
- `engine/ops/backup_rotacao.py` [sem-import]: Rotacao do backup: mantem os ultimos 7 diarios + 4 semanais (v22x37u). {bloco2 classe C, proposta 28/11: 7 diarios + 4 semanais sobrepoe backup_retention; aposentar um dos dois apos o DONO escolher a politica}
- `engine/ops/backup_schedule.py` [sem-import]: Agendamento DIÁRIO do backup (decisão registrada FORA do repo). {classe A, reclassificado 28/11: alcancavel de scripts/run_backup_daily.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/ops/backup_status.py` [sem-import]: Estado simples do backup para o painel (v22x37u). {classe A, reclassificado 28/11: alcancavel de scripts/run_backup_daily.py, engine/api/painel_readonly.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/ops/ciclo_preso.py`: Vigia de ciclo preso (30/11, ordem do usuario): thread daemon que compara batimento do loop asyncio e do cycle-log (dentro da janela da borda) com o relogio; ao detectar registra UM erro por episodio (CICLO_PRESO/LOOP_PRESO, canal Erros com solucao) e despeja a pilha das threads em ciclo-preso-pilhas.log. Nunca cancela tarefa nem toca ordem/risco. Opt-in ODT_CICLO_PRESO=1 (ON no perfil do launcher); chamado so por scripts/aceite_1_live_demo.py. {classe A}
- `engine/ops/backup_espaco.py` [sem-import]: Guarda de espaco do backup (sem apagar nada). {classe A: alcancavel de scripts/run_backup_daily.py; opt-in por ODT_BACKUP_TETO_MB / ODT_BACKUP_MARGEM_LIVRE_MB, sem as envs = legado}
- `engine/ops/buy_sentinel.py` [sem-import]: Sentinela "sem caminho de compra" do ensaio caçador (fase 0). {bloco2 classe E, proposta 28/11: sentinela do ensaio cacador; ferramenta}
- `engine/ops/coletor_fontes.py` [sem-import]: Coletor agendado das fontes APROVADAS (offline/demo, fila local). {classe A, reclassificado 28/11: alcancavel de scripts/run_coletor.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/ops/config_export.py` [sem-import]: Exportar/Importar configuracao (setup + engrenagem): preferencias sem senha; cofre SO cifrado AES-256-GCM + scrypt com senha definida no export, import fail-closed. {ligado nas rotas /config/exportar e /config/importar de engine/api/config_local.py, gated loopback; segue sem-import porque as raizes do checa_modulos nao incluem o painel; teste tests/test_config_export_import.py}
- `engine/ops/cut_epoch.py`: Epoch de corte do banco principal (TimesFM/MiroFish cortados, 08/11/2026).
- `engine/ops/demo_guard.py`: Guarda de ambiente: tentativa de operar em REAL é SEMPRE bloqueada.
- `engine/ops/durable_json.py`: Escrita durável de um arquivo pequeno de estado/saída (JSON ou texto).
- `engine/ops/filelock.py`: Lock de arquivo portável para seções críticas locais.
- `engine/ops/first_use_flow.py` [sem-import]: Fluxo de primeiro uso: cada etapa só vira "ok" com PROVA DO OBJETIVO. {lote A: ligado nas escritas de engine/api/primeiro_uso.py (termos e teste-restore com clientes injetados); segue na lista sem-import porque as raizes do checa_modulos nao incluem o painel}
- `engine/ops/health_alert.py` [sem-import]: B4: health alert com cooldown. SÓ PREPARA: devolve o alerta para o dono do {classe A, 28/11: ligado ao /saude do painel 24/7 (engine/api/painel_estatico.py, alertas_novos com cooldown; so prepara, nao envia)}
- `engine/ops/http_fetchers.py` [sem-import]: Fetchers HTTP reais para o coletor (item b). Cada fetcher tem cooldown {classe A, reclassificado 28/11: alcancavel de scripts/run_coletor.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/ops/linkguard.py`: Detecta symlink e junction do Windows (is_link, fail-closed); responsabilidade nova, o is_symlink() nao ve junction.
- `engine/ops/news_boot_diag.py`: Diagnostico de boot (so leitura) dos caminhos efetivos de noticias e linhas por fonte do news.sqlite, linha JSON unica no stdout; flag ODT_NEWS_BOOT_DIAG OFF. {pacote 6 diag; nada de ordem; Driver liga so no DRY}
- `engine/ops/real_config.py`: Configuracao do modo REAL (v22x37) - fail-closed por padrao.
- `engine/ops/real_executor.py`: Executor do modo REAL (v22x37) - NUNCA compra sozinho.
- `engine/ops/real_guard.py`: Guarda do modo REAL (v22x37) - fail-closed, espelha o demo_guard.
- `engine/ops/saldo_json.py`: saldo.json do runner (30/11, ordem do usuario): grava o saldo DEMO ja conhecido (boot via session.balance, balance_after do recibo, settle = saldo + sell_price) sem request extra; so demo/USD; leitura com ts_epoch e idade maxima 10 min (velho = sem dado). Opt-in ODT_SALDO_JSON=1 (OFF); usado por scripts/aceite_1_live_demo.py e engine/application/forex_demo_relay.py. {pacote 7}
- `engine/ops/secret_store.py`: Armazenamento de segredos por usuário do Windows via DPAPI (primeiro uso).
- `engine/ops/setup_checks.py` [sem-import]: Diagnósticos OFFLINE das etapas do primeiro uso (backend, sem UI, sem rede; nunca promovem a ok nem rebaixam etapa provada). {lote A: ligado em POST /config/primeiro-uso/diagnostico-offline via engine/api/primeiro_uso.py, escrita gated por config_local; segue na lista sem-import porque as raizes do checa_modulos nao incluem o painel}
- `portable/windows_manifest.py`: Preflight de fontes leves (fechamento AST, dependencia nao revisada, import dinamico, link/junction via linkguard); chamado por `scripts/empacota_runner.py` (fail-closed) antes do MANIFEST; 28/11 saiu de classe C.
- `engine/ops/setup_state.py` [sem-import]: Estado de configuração do "primeiro uso" (backend offline, sem UI). {classe E (fora do runtime), 28/11: so importado por first_use_flow e setup_checks (tambem E); instalador atual nao o usa}
- `engine/ops/sql_allowlist.py` [sem-import]: Allowlist SQL por fase via sqlite3 authorizer (ensaio caçador fase 0). {bloco2 classe E, proposta 28/11: allowlist SQL do ensaio cacador; ferramenta}
- `engine/ops/supervisor.py` [sem-import]: B4: máquina de estados de supervisão, NÃO deploy em produção. PURA: quem roda o {bloco2 classe D, proposta 28/11: maquina de estados de supervisao, nao deploy em producao; falta fiacao}
- `engine/ops/verified_demo_readonly.py` [sem-import]: Legacy VRTC DEMO verification, read-only balance/proposal. No buy interface. {bloco2 classe E, proposta 28/11: verificacao DEMO legada readonly; ferramenta}

## engine/(raiz)

- `engine/alerts.py`: Fila assíncrona de mensagens; transporte fica sob responsabilidade do dono.
- `engine/coletor.py` [sem-import]: Entrypoint do coletor contínuo (a): python -m engine.coletor --data-dir PASTA
- `engine/ops/coleta_publica_deriv.py` [sem-import]: Coleta publica EURUSD (ticks e candles 15m parciais) da Deriv, so dados, sem conta/ordem; ROOT por --root ou ODT_COLETA_ROOT (sem default); lock de kernel, escada de recusas, checkpoints. {classe A, porte do coletor reviewed-v10 do host 28/11, chamado por scripts/coletor_launch.py do pacote instalado; novo, nao duplica engine/coletor.py (outro escopo)}
- `engine/ops/coleta_publica_escada.py` [sem-import]: Escada de recusas do coletor publico (cooldown, latch, espera de abertura verificada), estado em arquivo com latch duravel. {classe A, porte do ladder v2 do reviewed-v10 28/11; consumido por coleta_publica_deriv.py}
- `engine/ops/coleta_universo.py` [sem-import]: Coletor PUBLICO do universo forex (25 pares, 1 websocket, 1 subscribe a cada 2 s), sqlite unico WAL com candles de 60 s fechados; entrypoint python -m engine.ops.coleta_universo, flag ODT_COLETA_UNIVERSO OFF. {pacote 6 prioridade 1; reusa escada e frames de coleta_publica_deriv; v3_5 intocado; launcher com pins scripts/coletor_universo_launch.py; ativacao = Driver instalar depois do DRY}
- `engine/ops/erros_log.py`: Log de erros com solucao (ODT_ERROS_LOG): errors.jsonl + catalogo por codigo + linha no canal invalid-responses -> relay -> odt_erros (assistente 30/11).
- `engine/ops/jsonl_seguro.py`: Trilha JSONL de escrita atomica (1 os.write O_APPEND + fsync sob lock) e leitor que ignora a ultima linha incompleta (assistente 30/11 BRT; launcher-continuo.jsonl).
- `engine/ops/warming_up.py`: Estado explicito warming_up (n/50 velas M1 fechadas) por par, so log em _decision_details; flag ODT_WARMING_UP_ESTADO OFF. {pacote 6 diag; nao muda voto, reason_code, quorum nem ordem}
- `engine/collector_health.py`: Observação local de frescor dos registros persistidos pelos coletores.
- `engine/collector_work.py` [sem-import]: Ponte stop(threading.Event) -> asyncio para o coletor contínuo (fiação (a)).
- `engine/config.py`: Configuração do motor. Completo: não alterar salvo nova variável de ambiente.
- `engine/health.py`: Endpoint leve para reportar a saúde do motor.
- `engine/models.py`: Modelos de dados do motor. Completo: estas estruturas são o contrato entre as camadas.
- `engine/orchestrator.py`: Ciclo de análise e operação do motor.
- `engine/reporting.py` [sem-import]: Relatório periódico (ex.: 8h) — síntese curta em português para canal-privado.
- `engine/reporting_desempenho.py`: Relatorio de desempenho (item 5 + 4 itens 15:23). So leitura, so exibicao.

## engine/relay

- `engine/relay/browser_fallback_guard.py` [sem-import]: Offline safety boundary for a future embedded browser. Not a browser driver. {bloco2 classe D, proposta 28/11: fronteira de seguranca para browser embutido futuro; sem browser, incompleto}
- `engine/relay/guarded_runner.py` [sem-import]: Trabalho async com latch síncrono e cancelamento limitado; sem processos filhos. {classe A, reclassificado 28/11: alcancavel de portable/launcher.py, scripts/capture_deriv_public.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/relay/public_api_diagnostic.py`: One-shot current public endpoint diagnostic. Never invoked at import.
- `engine/relay/public_capture.py` [sem-import]: Coletor público somente-leitura de candles da Deriv (público, sem token). {classe A, reclassificado 28/11: alcancavel de portable/launcher.py, scripts/capture_deriv_public.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/relay/resource_guard.py`: Autovigilância da ponte: amostrada, não é hard cap do sistema. {classe A, reclassificado 28/11 (HIP confirmado por leitura): importado por engine/jobs/news_runtime.py (resource_compat) e engine/jobs/local_ecosystem_cycle.py; backend Windows proprio, shim de resource so no Linux; sem-import era import lazy}

## engine/risk

- `engine/risk/forex_control.py`: Offline persistent controls. Caller supplies isolated DB, not account proof.
- `engine/risk/forex_persistent_session.py`: Explicit isolated-DB startup binding. No client/auth/order/automatic restart.
- `engine/risk/forex_settlement.py`: Offline observer for a canonical F16 settlement in the caller's transaction.
- `engine/risk/forex_stake_cfg.py`: Cfg congelada da sessao forex (stake decimal ate 2 casas e limites de perda manuais opcionais), minimo Deriv resolvido (contracts_for/proposal/reserva) e avisos de log. Unica fonte da stake: launcher, RiskManager e executor leem daqui. Sem rede, sem ordem.
- `engine/risk/stake_regra.py`: Regra unica do valor do stake (Decimal, finito, maior que zero, no maximo 2 casas pelo VALOR; usd_positivo tambem usada pelo cfg). Usada por forex_decision_quote, ledger/stake_gravado e resolve_reserva_orfa. Sem rede, sem ordem.
- `engine/risk/forex_perda_dia.py`: Net do dia da conta (Decimal; soma de settle_profit liquidado desde 00:00 de America/Sao_Paulo), inicio do dia BRT e ref unico da conta a partir de pair_scopes (fail-closed, log em stderr). Usado pelo RiskManager.check_forex_limite_diario (reserva e UNKNOWN) e pelo gate 3B.
- `engine/risk/forex_streak.py`: Offline observed-settlement order, not broker order or account authority.
- `engine/risk/forex_strict_database.py` [sem-import]: Explicit new DEMO risk DB provisioning and strict restart, no host wiring.
- `engine/risk/manager.py`: Gerente de risco: regras duras que nenhum agente quebra.

## engine/signals

- `engine/signals/chart_study.py`: Estudo de grafico calculado (DONO, aprovado; +DI/-DI item 8).
- `engine/signals/filters.py`: Filtros numéricos e portões de 'não operar'.
- `engine/signals/hunter.py`: Caçador: varredura ampla e contínua dos 25 pares reais. SHADOW-ONLY.
- `engine/signals/indicators.py`: Indicadores técnicos com pandas-ta. TAREFA 03 implementa.
- `engine/signals/price_structure.py`: Estrutura de preço para opções binárias (Deriv) - código offline e testável.
- `engine/signals/sweep_retest.py`: Bounded generic offline sweep/retest OBSERVATION detector (shadow only).
- `engine/signals/volume_profile.py` [sem-import]: Perfil de volume OHLCV aproximado, somente sombra e sem ordens.
- `engine/signals/vwap.py` [sem-import]: VWAP intradiário com bandas de desvio padrão ponderado por volume.

## engine/stats

- `engine/stats/history.py` [sem-import]: Cálculo offline de estatísticas por regime e situações semelhantes.

## engine/storage

- `engine/storage/continuo_status.py` [sem-import]: Leitor SOMENTE-LEITURA dos registros REAIS do runner continuo {classe A, reclassificado 28/11: alcancavel de engine/api/painel_readonly.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/storage/db.py`: Acesso ao SQLite. Completo: helpers prontos para todas as camadas.
- `engine/storage/criterio_desligar.py`: Criterio PURO de desligamento de flag; ligado na revisao semanal como decisao/aviso ao dono, sem switching automatico.
- `engine/storage/flags_episodio.py`: Framework de flags ODT_FLAG por episodio, SOMENTE LEITURA; alcancavel via carimbo_flags na revisao semanal.
- `engine/storage/migracoes.py`: Runner de migracao do omni.db por PRAGMA user_version (#96): aditivo, backup + transacao, fail-closed se versao maior; chamado por engine/storage/db.py connect().
- `engine/storage/medidor_acerto.py`: Medidor de acerto sinal x resultado, SOMENTE LEITURA do omni.db (fase 0). {alcancavel de engine/api/continuo_readonly.py (rota /continuo/medidor-acerto) quando a API sobe; sem raiz de script}
- `engine/storage/carimbo_flags.py`: Carimbo das FLAGS_VALIDAS a partir do env, fail-closed; ligado na revisao semanal.
- `engine/storage/medidor_estatistica.py`: Estatistica pura do medidor: breakeven(payout)=1/(1+payout), intervalo de Wilson, payout observado. {F2 (i); so testes importam}
- `engine/storage/medidor_flags.py`: Medidor por flag, SOMENTE LEITURA; ligado na revisao semanal.
- `engine/storage/payout_sinal_medicao.py`: Medicao pura do payout do sinal (item 11): compara cotado do contrato com o usado na decisao (convencao TOTAL), tolerancia 0,05 constante, flag ODT_ITEM11_PAYOUT_SINAL ligada por padrao; so registra no journal/audit, NUNCA bloqueia. {classe A: importada por engine/orchestrator.py no ciclo forex}
- `engine/storage/ajustes_demo.py`: Leitura fail-closed dos 2 toggles DEMO 96 do Ajustes (itens 1/21): config-local.json ausente/invalido = OFF; diff para o journal de quem/quando. {classe A: importada pelo runner no ciclo}
- `engine/storage/raiox_operacao.py`: Raio-x por operacao (hash canonico) e verificador; ligado na revisao semanal so com contagens/hash agregado, sem identificadores.
- `engine/storage/relatorio_breakeven.py`: Relatorio acerto vs breakeven com IC de Wilson, SOMENTE LEITURA; ligado na revisao semanal.
- `engine/storage/forex_agent_settlement_json.py`: Per-agent settlement memory mirror; never fabricates votes or outcomes.
- `engine/storage/forex_demo_memory_json.py`: Snapshot JSON atomico da memoria DEMO (recusas e stats do supervisor); espelho local, nao substitui ledger nem autoriza ordens.
- `engine/storage/forex_demo_state.py` [sem-import]: Read-only restored DEMO host history, not live broker state or prompt memory. {bloco2 classe E, proposta 28/11: historico DEMO restaurado, readonly; ferramenta}
- `engine/storage/forex_operation_json.py`: Espelho JSON local por operação; não substitui ledger nem autoriza ordens.
- `engine/storage/forex_operation_store.py`: Armazenamento de operacoes JSON com particao diaria (rascunho f, NAO ligado ao runner).
- `engine/storage/forex_shadow_json_export.py` [sem-import]: Exportação explícita do outbox DEMO para espelho JSON, sem ack nem ordens. {bloco2 classe E, proposta 28/11: exportacao explicita do outbox DEMO; ferramenta}
- `engine/storage/forex_status.py` [sem-import]: Bounded read-only journal projection for eleven Forex roles. No execution. {classe A, reclassificado 28/11: alcancavel de engine/api/painel_readonly.py (grafo de imports ast, inclui import lazy); ativacao = ligar a entrada, sem mudar codigo}
- `engine/storage/panel_json.py`: Persistencia JSON dos ciclos do painel (dono, item b:

## engine/ui

- `engine/ui/homologacao.py` [sem-import]: Homologacao OFFLINE do servidor WS da UI. Loopback 127.0.0.1, DB descartavel, {bloco2 classe E, proposta 28/11: homologacao offline do WS; ferramenta}
- `engine/ui/protocol.py` [sem-import]: Protocolo UI<->motor (baseado na proposta CONTRATO-DADOS.md v1 da Frente G; campos ainda a confirmar com a G). {bloco2 classe D, proposta 28/11: protocolo UI<->motor v1; falta UI conectada}
- `engine/ui/ws_adapter.py` [sem-import]: Adapter do servidor WS para o Lifecycle (somente 127.0.0.1, read-only de estado). Expoe start/stop/stopped. {bloco2 classe D, proposta 28/11: adapter WS do Lifecycle; falta UI conectada}
- `engine/ui/ws_server.py` [sem-import]: Servidor WebSocket local (somente 127.0.0.1). Sem Deriv, sem rede externa. {bloco2 classe D, proposta 28/11: servidor WS local 127.0.0.1; falta UI conectada}
- `engine/ops/backup_rotacao_24h7d.py`: rotacao 24 horarias + 7 diarias (30/11, ordem do usuario): mantem os 24 backups mais novos e o ultimo de cada um dos 7 dias UTC; apaga o resto so na pasta de backup do proprio Omni, reaproveitando as travas de rotaciona_backups (par verificado, nunca o mais recente, sem symlink, file lock). Roda tambem com o teto cheio. Opt-in ODT_ROTACAO_24H_7D=1 (OFF = rotacao legada).

- `engine/storage/halt_status.py`: Leitura limitada do codigo HALT sem detalhes livres; painel local e relay.
- `engine/data/confidence_calibration.py`: Calibracao isotonica da confianca (item 12 rev4). Pura, sem IO; mapa so com >=100 ops liquidadas.
- `engine/data/calibracao_estabilidade.py`: Estabilidade da calibracao confianca x acerto (item 12): split-half fora da amostra + consistencia com o medidor; veredito {estavel, desvio_split_half, desvio_medidor, n}, None sem amostra minima. Pura, sem IO; telemetria (regra 20).
- `engine/data/latencia_medicao.py`: Medicao de latencia borda/intencao/preenchimento + slippage (item 13 rev4). Pura, sem IO.
- `engine/data/revisao_semanal.py`: Revisao automatica semanal de domingo (item 19 rev4). Relatorio + sugestoes tighten-only; nunca aplica. Pura, sem IO.
- `engine/risk/stake_cadeia.py`: Cadeia do stake final (3B rev4: base fixa/Kelly limitado, tiers 0.65/0.55, forcada vira sombra, streak x0.5, clamp limite diario opcional). Pura, sem IO.
- `engine/data/payout_peso.py`: Payout como peso (item 4 rev4): breakeven = 1/payout + 3pp, fator clampado [0.80;1.25]. Pura, sem IO.
- `engine/data/peso_scorecard.py`: Pesos por desempenho via evidence_scorecard (item 5): junta journal (payout real, state='settled') com votos da agents-memory por contract_id, agrega multiplicador por par com piso ATIVO 0.5 (sombra fica 0.25) e compoe no policy_weights pela media geometrica do peso de entrada e do peso com o multiplicador aplicado (base * sqrt(mult), sem contagem dupla — a mesma evidencia nao empurra o peso duas vezes; sem evidencia o peso sai byte-identico), clamp [0.5;2.0], versao inalterada; fail-closed = pesos originais. Pura, sem IO, sem relogio.
- `engine/data/peso_regime.py`: Pesos por regime de mercado (item 17): junta journal (payout real, state='settled', signals.regime) com votos da agents-memory por contract_id, agrega multiplicador por agente+regime (sem par; amostra minima 30 ops) com piso ATIVO 0.5 e compoe no policy_weights pela media geometrica do peso de entrada (Beta + scorecard) e do peso com o multiplicador aplicado (base * sqrt(mult_regime), sem contagem dupla — a mesma evidencia nao empurra o peso tres vezes; sem regime ou sem evidencia o peso sai byte-identico), clamp [0.5;2.0], versao inalterada; fail-closed = pesos originais. Pura, sem IO, sem relogio.
- `engine/data/par_hora_bloqueio.py`: Bloqueio par×hora (item 3 rev4): n>=30, acerto < breakeven-2pp, tighten-only, sombra (regra 20). Pura, sem IO.
- `engine/data/journal_ops.py`: Ops liquidadas do journal para o aprendizado par×hora (itens 3+10): leitura read-only (order_intents JOIN decisions JOIN signals, state='settled') no formato do avalia (decided_at da decisao, symbol, result, profit); fail-closed = [] (nunca quebra a borda).
- `engine/data/multi_par_politica.py`: Politica multi-par por borda (item 1 rev4) + regra de pernas (item 16): sem teto por borda/par, empilhar mesma direcao, oposta bloqueia, mesma moeda mesmo sinal recusa em pares diferentes; SINTETICO PROIBIDO (15:16): fora do universo dos 25 = recusa auditavel. Pura, sem IO.
- `engine/ops/flags_update1.py`: Flags do 1o update (ODT_MULTI_PAR, ODT_STAKE_CADEIA, ODT_PAR_HORA_SOMBRA) - default do build LIGADO (15:23), '0' = rollback, valor estranho = fail-closed.
- `engine/data/sombra_estado.py`: Persistencia do estado de sombra do 3B (regra 20) - JSON atomico por work_root, leitura fail-closed.
- `engine/data/plano_borda.py`: Plano por borda (ligacao 3B) - combina multi_par_politica.seleciona() + stake_cadeia.stake_final() por contrato, com limite diario em cascata; item 11: com coleta pre-staging (payout/duration_s=900) a prioridade do dispatch e o EV 15min (seleciona_contrato_15min), duvida recusa so o candidato, EV<=0 vai por ultimo sem bloquear, symbol/direction nunca trocam; UM caminho de decisao DEMO/REAL (15:26), sem conta/broker no modulo. Pura, sem IO, sem reserva.
- `engine/application/reserva_plano.py`: Reservas do plano por borda (ligacao 3B) - planos -> pedidos de reserva ordenados com vinculo cycle_id+symbol (proposal_id); sombra NUNCA gera reserva (so registro); duplicata de par fail-closed. Pura, sem IO.
- `engine/application/execucao_plano.py`: Execucao ordenada das reservas (ligacao 3B) - um contrato por vez, gate pre-dispatch (hotfix 4) re-lido ANTES de cada um; PAUSAR entre a 1a e 2a compra barra so as seguintes; excecao do aplicador para o loop sem desfazer as anteriores. Pura, gate/aplicador injetados.
- `engine/application/dispatch_multi_ciclo.py`: Orquestrador do ciclo multi-par (ligacao 3B, default-OFF via ODT_MULTI_PAR) - candidatos -> plano_borda (prioridade EV 15min item 11 quando ha coleta pre-staging; ev_15min no retorno) -> reservas_do_plano (cycle_id+symbol) -> executar_reservas (gate por contrato) -> sombras registradas antes de qualquer reserva (regra 20). Pura, gate/aplicador/sombra injetados; UM caminho DEMO/REAL.
- `engine/application/borda_fases.py`: Execucao da borda multi-par em fases (A0 quote, A1 reserva, B compra) com turnos por contrato, barreira entre fases e aborto do resto da borda por recusa da API (so com ODT_MULTI_PAR e mais de 1 contrato; 1 contrato segue o caminho legado). Fecha pendentes no finally (resolved_no_buy, zero intent aberta). Sem I/O proprio: relogio, sleep e fechamento injetados.
- `engine/application/par_hora_sombra_ciclo.py`: Parxhora em sombra no ciclo (ligacao 3B, item 3 rev4 + regra 20) - avalia historico, funde tighten-only persistido (sombra_estado) e MARCA candidatos que o bloqueio pegaria (par_hora_sombra=True); NUNCA remove/recusa; store corrompido = nada marca (fail-closed).
- `engine/application/aplicador_contrato.py`: Aplicador por contrato (ligacao 3B) - UM pedido do reserva_plano pelo MESMO caminho atomico de hoje (prepare_demo_reservation -> snapshot do intent fresco -> kernel default-OFF pronto para dispatch_once na entrada); vinculo cycle_id+symbol conferido fail-closed contra proposal_id e simbolo da decisao. Sem buy/socket/retry proprios.
- `engine/application/coleta_paralela_borda.py`: Coleta paralela top-N da borda (item 1) - top-N do ranking em paralelo com teto de concorrencia (nao de posicoes), analise continua dos 25 pares, erro/timeout isolado por par, ordem do ranking preservada; so coleta, gates/reserva/dispatch intactos.
- `engine/application/votacao_paralela_borda.py`: Votacao LLM multi-par em paralelo (item 1) - top-N do ranking votado em paralelo reutilizando a primitiva de coleta paralela, teto de concorrencia (nao de posicoes), analise continua dos 25 pares, erro/timeout por par isolado, ordem do ranking preservada, cancelamento propaga; so vota, gates/reserva/dispatch/politica multi-par intactos. Ligado no pipeline da borda: onda dos pares pre-coletados votada em paralelo (prep+voto por par com estado proprio, deadline LLM por refcount, reconnect/sonda serializados), consumo sequencial na ordem do ranking com gates/quorum/politica intactos.
- `engine/application/analise_continua.py`: Analise continua fora da borda (frente 2) - scheduler escalonado dos 25 pares (vencimento proprio por par, sem rajada nem espera pela borda M15), cache com TTL cortando re-analise/cota, cota rate-aware reservada no medidor antes de analisar (sem cota adia, nunca descarta nem analisa sem cota) e decisao despachada na hora pelo MESMO dispatch multi-par com idempotencia por decisao (stake/limite diario/HALT intactos). Puro, relogio/gate/aplicador injetados, sem buy/socket proprios; ligado no runner via analise_continua_runner (staging fora da borda, flag ODT_ANALISE_CONTINUA ligada no perfil do instalador).
- `engine/application/analise_continua_runner.py`: Ligacao da analise continua no runner vivo (frente 2) - staging por par fora da borda com TTL e vinculo symbol/direction fail-closed, loop do scheduler (guarda fora-da-borda, HALT barra antes de analisar, erro isolado), merge do pacote fresco no staging 3B da borda sem sobrescrever par da borda e aplicador do staging para o dispatch continuo provado no dry/soak DEMO. Compra fora da borda no vivo nao liga (tail amarrado a janela da borda); dispatch/protecoes sao os da borda.
- `engine/data/auditoria_decisao.py`: Registro auditavel por decisao da borda multi-par (itens 6, 9, 12 e 17) - payload puro da linha auditoria_decisao do cycle-log: peso por papel com piso/teto e amostra global/do par (item 6), stake e limites de perda configurados em vigor com ausencia explicita e stake final com motivos (item 9), confianca bruta/aplicada com rotulo, amostra do mapa e tier nos limiares da cadeia (item 12), regime com delta de peso por papel provando mudanca (item 17). So observabilidade, valor invalido vira None, sem identificador de conta/contrato. Pura, sem IO.
- `engine/application/candidatos_borda.py`: Candidatos da borda (ligacao 3B) - selecoes por par do runner -> entrada do orquestrador, com calibracao isotonica quando ha mapa (item 12); forcada=True marcada (cadeia manda para sombra); payout/duration_s pre-staging repassados verbatim p/ selecao EV 15min (item 11). Pura, sem IO.
- `web/app/RaioXAba.tsx` + `web/lib/raiox-painel.ts`: aba Raio-X do painel (item 22), le trades/status do relay, refresh 30s com aba aberta.
- `docs/GUIA_USUARIO_DEMO.md`: guia do usuario DEMO com troubleshooting sintoma/log/acao.
