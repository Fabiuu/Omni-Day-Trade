# Classificacao dos 171 modulos sem import conhecido (etapa 3)

Base: lista de 171 em docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt antes da etapa 3,
confrontada com docs/INVENTARIO_MODULOS.md (alcance AST das 3 raizes),
docs/REVISAO_MODULOS_FALTANDO_LIGACAO.md (decisao proposta por modulo) e
docs/MODULOS_LEGADO.txt. NENHUM modulo foi apagado: "lixo candidato" e so
lista para conferencia do dono, modulo a modulo, antes de qualquer remocao.

## Resumo

- ligado agora (etapa 3): 7
- ja alcancavel (lista desatualizada, removido da lista): 25
- funcao real, etapa propria: 110
- lixo candidato (so lista, nao apagar sem conferir): 29

Subcategorias de "funcao real, etapa propria" (classe mecanica do
inventario / decisao da revisao):

- ativo via script / sem revisao: 34
- faltando ligacao / ATIVO fora das 3 raizes: 7
- faltando ligacao / FERRAMENTA (entrada manual): 2
- faltando ligacao / FERRAMENTA de teste: 3
- faltando ligacao / LIGAR (depende de decisao): 1
- faltando ligacao / MANTER PREPARADO: 31
- ferramenta / sem revisao: 18
- incompleto / ATIVO fora das 3 raizes: 1
- incompleto / FERRAMENTA de teste: 2
- incompleto / MANTER PREPARADO: 11

Subcategorias de "lixo candidato":

- coberto/duplicado por modulo ativo: 3
- legado parado (docs/MODULOS_LEGADO.txt): 26

Os 5 antigos ligados nesta etapa sao os cinco de medicao preparados
nas frentes F2/F3 e listados primeiro na revisao (criterio_desligar,
carimbo_flags, medidor_flags, raiox_operacao, relatorio_breakeven);
flags_episodio ficou alcancavel junto, via carimbo_flags.

## ligado agora (etapa 3) (7)

- `engine/data/rss_connector.py`
- `engine/storage/criterio_desligar.py`
- `engine/storage/carimbo_flags.py`
- `engine/storage/flags_episodio.py`
- `engine/storage/medidor_flags.py`
- `engine/storage/raiox_operacao.py`
- `engine/storage/relatorio_breakeven.py`

## ja alcancavel (lista desatualizada, removido da lista) (25)

- `engine/application/candidatos_borda.py`
- `engine/application/dispatch_multi_ciclo.py`
- `engine/application/execucao_plano.py`
- `engine/application/par_hora_sombra_ciclo.py`
- `engine/application/reserva_plano.py`
- `engine/data/confidence_calibration.py`
- `engine/data/fed_demo_window.py`
- `engine/data/gdelt_doc.py`
- `engine/data/journal_ops.py`
- `engine/data/latencia_medicao.py`
- `engine/data/multi_par_politica.py`
- `engine/data/par_hora_bloqueio.py`
- `engine/data/payout_peso.py`
- `engine/data/peso_regime.py`
- `engine/data/peso_scorecard.py`
- `engine/data/plano_borda.py`
- `engine/data/revisao_semanal.py`
- `engine/data/sombra_estado.py`
- `engine/jobs/rss_recovery.py`
- `engine/ops/ciclo_preso.py`
- `engine/ops/flags_update1.py`
- `engine/relay/resource_guard.py`
- `engine/risk/stake_cadeia.py`
- `engine/storage/medidor_acerto.py`
- `engine/storage/medidor_estatistica.py`

## funcao real, etapa propria (110)

- `engine/agents/directional_adapter.py` — ativo via script
- `engine/agents/directional_scoreboard.py` — ativo via script
- `engine/agents/evidence_context.py` — faltando ligacao; MANTER PREPARADO
- `engine/agents/fixture_archive.py` — ativo via script
- `engine/agents/memory_archive_index.py` — faltando ligacao; MANTER PREPARADO
- `engine/agents/memory_capacity.py` — faltando ligacao; MANTER PREPARADO
- `engine/agents/memory_consolidation.py` — faltando ligacao; LIGAR (depende de decisao)
- `engine/agents/memory_replay.py` — ferramenta
- `engine/agents/pipeline_trace.py` — ativo via script
- `engine/agents/research_budget.py` — faltando ligacao; MANTER PREPARADO
- `engine/agents/speech_balloons.py` — incompleto; MANTER PREPARADO
- `engine/api/config_local.py` — ativo via script
- `engine/api/continuo_readonly.py` — faltando ligacao; ATIVO fora das 3 raizes
- `engine/api/forex_readonly.py` — faltando ligacao; MANTER PREPARADO
- `engine/api/main.py` — ativo via script
- `engine/api/painel_estatico.py` — incompleto; ATIVO fora das 3 raizes
- `engine/api/painel_readonly.py` — incompleto; MANTER PREPARADO
- `engine/api/painel_readonly_main.py` — ferramenta
- `engine/api/primeiro_uso.py` — faltando ligacao; ATIVO fora das 3 raizes
- `engine/api/private_server.py` — ferramenta
- `engine/application/aplicador_contrato.py` — faltando ligacao; MANTER PREPARADO
- `engine/application/composer.py` — faltando ligacao; MANTER PREPARADO
- `engine/application/drive_oauth.py` — faltando ligacao; ATIVO fora das 3 raizes
- `engine/application/forex_dedicated_demo_session.py` — ativo via script
- `engine/application/forex_demo_buy_flag.py` — ativo via script
- `engine/application/forex_demo_monitor_collectors.py` — ativo via script
- `engine/application/omni_app_bootstrap.py` — ferramenta
- `engine/application/session_binding.py` — faltando ligacao; MANTER PREPARADO
- `engine/application/sources_runner.py` — faltando ligacao; MANTER PREPARADO
- `engine/application/windows_credential.py` — ativo via script
- `engine/backtest/capture_confidence.py` — ativo via script
- `engine/backtest/collector_sqlite_harness.py` — ferramenta
- `engine/backtest/paper_rise_fall.py` — faltando ligacao; FERRAMENTA de teste
- `engine/backtest/runner.py` — faltando ligacao; FERRAMENTA de teste
- `engine/backtest/team_comparison.py` — ferramenta
- `engine/bridge/agent_view.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/authenticated_ingress.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/deadline_transport.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/https_transport.py` — incompleto; MANTER PREPARADO
- `engine/bridge/nonce_store.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/pairing.py` — ferramenta
- `engine/bridge/panel_display_age.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/panel_receiver_fixture.py` — ferramenta
- `engine/bridge/panel_snapshot.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/relay_ref.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/snapshot_producer.py` — faltando ligacao; MANTER PREPARADO
- `engine/bridge/telemetry.py` — incompleto; MANTER PREPARADO
- `engine/coletor.py` — ferramenta
- `engine/collector_work.py` — incompleto; MANTER PREPARADO
- `engine/data/backfill.py` — ferramenta
- `engine/data/candle_import.py` — ativo via script
- `engine/data/forex_public_catalog_process.py` — ativo via script
- `engine/data/history_normalization.py` — ativo via script
- `engine/data/rate_calendars.py` — ativo via script
- `engine/data/rss_fixtures.py` — ferramenta
- `engine/data/tick_recorder.py` — incompleto; MANTER PREPARADO
- `engine/data/w3_selection_audit.py` — ferramenta
- `engine/execution/buy_port.py` — incompleto; MANTER PREPARADO
- `engine/execution/intent_guard.py` — faltando ligacao; MANTER PREPARADO
- `engine/execution/open_prepare.py` — faltando ligacao; MANTER PREPARADO
- `engine/execution/order_reconcile.py` — incompleto; MANTER PREPARADO
- `engine/execution/startup_read.py` — faltando ligacao; MANTER PREPARADO
- `engine/jobs/backup.py` — incompleto; MANTER PREPARADO
- `engine/jobs/ecosystem_health.py` — ativo via script
- `engine/jobs/fixture_execution_report.py` — ferramenta
- `engine/jobs/forex_public_smoke.py` — ferramenta
- `engine/jobs/hunter_shadow_rehearsal.py` — ferramenta
- `engine/jobs/macro_runtime.py` — ativo via script
- `engine/jobs/paper_calibration_cycle.py` — ativo via script
- `engine/jobs/retencao.py` — ferramenta
- `engine/jobs/rss_continuous.py` — ferramenta
- `engine/launcher/__main__.py` — incompleto; MANTER PREPARADO
- `engine/launcher/controller.py` — faltando ligacao; FERRAMENTA (entrada manual)
- `engine/launcher/win_api.py` — faltando ligacao; FERRAMENTA (entrada manual)
- `engine/launcher/win_tray.py` — faltando ligacao; MANTER PREPARADO
- `engine/ops/backup.py` — ativo via script
- `engine/ops/backup_drive.py` — faltando ligacao; ATIVO fora das 3 raizes
- `engine/ops/backup_durable.py` — ativo via script
- `engine/ops/backup_espaco.py` — ativo via script
- `engine/ops/backup_fontes.py` — ativo via script
- `engine/ops/backup_retention.py` — ativo via script
- `engine/ops/backup_rotacao.py` — ativo via script
- `engine/ops/backup_rotacao_24h7d.py` — ativo via script
- `engine/ops/backup_schedule.py` — ativo via script
- `engine/ops/backup_status.py` — ativo via script
- `engine/ops/buy_sentinel.py` — incompleto; FERRAMENTA de teste
- `engine/ops/coleta_publica_deriv.py` — ativo via script
- `engine/ops/coleta_publica_escada.py` — faltando ligacao; MANTER PREPARADO
- `engine/ops/coleta_universo.py` — ativo via script
- `engine/ops/coletor_fontes.py` — ativo via script
- `engine/ops/first_use_flow.py` — faltando ligacao; MANTER PREPARADO
- `engine/ops/health_alert.py` — faltando ligacao; MANTER PREPARADO
- `engine/ops/http_fetchers.py` — ativo via script
- `engine/ops/setup_checks.py` — faltando ligacao; MANTER PREPARADO
- `engine/ops/setup_state.py` — faltando ligacao; MANTER PREPARADO
- `engine/ops/sql_allowlist.py` — incompleto; FERRAMENTA de teste
- `engine/ops/supervisor.py` — faltando ligacao; MANTER PREPARADO
- `engine/ops/verified_demo_readonly.py` — faltando ligacao; FERRAMENTA de teste
- `engine/relay/browser_fallback_guard.py` — faltando ligacao; MANTER PREPARADO
- `engine/relay/guarded_runner.py` — faltando ligacao; ATIVO fora das 3 raizes
- `engine/relay/public_capture.py` — ativo via script
- `engine/reporting.py` — ativo via script
- `engine/risk/forex_strict_database.py` — ativo via script
- `engine/storage/continuo_status.py` — faltando ligacao; ATIVO fora das 3 raizes
- `engine/storage/forex_status.py` — faltando ligacao; ATIVO fora das 3 raizes
- `engine/ui/homologacao.py` — ferramenta
- `engine/ui/protocol.py` — incompleto; MANTER PREPARADO
- `engine/ui/ws_adapter.py` — faltando ligacao; MANTER PREPARADO
- `engine/ui/ws_server.py` — faltando ligacao; MANTER PREPARADO

## lixo candidato (so lista, nao apagar sem conferir) (29)

- `engine/agents/forex_candle_shadow_settlement.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/agents/forex_shadow_baselines.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/application/forex_collection_materializer.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/application/forex_observed_cycle.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/cftc_legacy_transform.py` — faltando ligacao; COBERTO
- `engine/data/dtrader_capture.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/extra_data_adapters.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/fontes_trilhob.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_news_capture_audit.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_observed_calendar.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_observed_context.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_observed_feed.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_observed_usd.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_prepared_context.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_proposal_transport.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_public_catalog_receipt.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/forex_universe_contract.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/data/macro_collector.py` — faltando ligacao; COBERTO
- `engine/data/public_research_contract.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/jobs/forex_context_demo.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/jobs/forex_demo_host.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/jobs/forex_shadow_queue.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/jobs/local_ecosystem_cycle.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/jobs/metric_context_cycle.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/signals/volume_profile.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/signals/vwap.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/stats/history.py` — faltando ligacao; COBERTO
- `engine/storage/forex_demo_state.py` — faltando ligacao; LEGADO (marcado parado)
- `engine/storage/forex_shadow_json_export.py` — faltando ligacao; LEGADO (marcado parado)

## Classificacao linha a linha (revisao do dono, nada apagado)

Contagem conferida no arquivo: 170 nomes listados (7 ligados na etapa 3 + 163 restantes); a ordem citava 164 sem import (171-7), divergencia de 1 nome registrada sem inventar modulo. NENHUM modulo ou arquivo apagado nesta revisao; remocao so depois de revisao do dono desta lista.

Classes: (a) util = ligado pelo consumidor real ou preparado com teste, ligacao em etapa propria quando falta consumidor seguro; (b) duplicado/substituido = substituto nomeado; (c) lixo candidato = legado parado sem consumidor, justificativa na linha, SOMENTE lista.

### ligado agora (etapa 3) (7)

- `engine/data/rss_connector.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Generic RSS Engine (Wave 1) - Public feeds, no API key. [com teste na suite]
- `engine/storage/criterio_desligar.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Criterio puro de desligamento de flag (fase 0, F3) - SEM wiring, SEM DDL. [com teste na suite]
- `engine/storage/carimbo_flags.py` — (a) util: ja ligado/alcancavel pelo consumidor real; (a) Carimbo das flags ativas para o cycle-log. [com teste na suite]
- `engine/storage/flags_episodio.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Framework de flags ODT_FLAG por episodio - SOMENTE LEITURA. [com teste na suite]
- `engine/storage/medidor_flags.py` — (a) util: ja ligado/alcancavel pelo consumidor real; F2: medidor de acerto por flag (consome episodio_flags). [com teste na suite]
- `engine/storage/raiox_operacao.py` — (a) util: ja ligado/alcancavel pelo consumidor real; (g) Raio-x por operacao + verificador, e (h) versao por operacao. [com teste na suite]
- `engine/storage/relatorio_breakeven.py` — (a) util: ja ligado/alcancavel pelo consumidor real; (i) Medicao honesta: acerto vs break-even 1/payout_total com IC. [com teste na suite]

### ja alcancavel (lista desatualizada, removido da lista) (25)

- `engine/application/candidatos_borda.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Candidatos da borda (ligacao 3B): converte as selecoes por par do runner (simbolo, direcao, confianca bruta) na entrada do orquestrador mult [com teste na suite]
- `engine/application/dispatch_multi_ciclo.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Orquestrador do ciclo multi-par (ligacao 3B, default-OFF via ODT_MULTI_PAR): o UNICO ponto de composicao que o dispatch chama por borda quan [com teste na suite]
- `engine/application/execucao_plano.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Execucao ordenada das reservas do plano (ligacao 3B): aplica os pedidos UM A UM, na ordem de prioridade, re-lendo o gate pre-dispatch (hotfi [com teste na suite]
- `engine/application/par_hora_sombra_ciclo.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Par×hora em sombra no ciclo (ligacao 3B, item 3 rev4 + regra 20): a cada borda, avalia o historico liquidado, funde o estado TIGHTEN-ONLY pe [com teste na suite]
- `engine/application/reserva_plano.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Reservas do plano por borda (ligacao 3B): converte a saida de engine.data.plano_borda.plano_borda() em pedidos de reserva ORDENADOS, um por  [com teste na suite]
- `engine/data/confidence_calibration.py` — (a) util: ja ligado/alcancavel pelo consumidor real; update1 3B item 12 (decisão registrada, refinado 14:41): calibracao da confianca - confianca 0.7 tem de acertar ~70%. [com teste na suite]
- `engine/data/fed_demo_window.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Offline DEMO helper for Fed statement window evaluation. [com teste na suite]
- `engine/data/gdelt_doc.py` — (a) util: ja ligado/alcancavel pelo consumidor real; GDELT DOC 2.0 API client for news context queries (Forex/macroeconomics). [com teste na suite]
- `engine/data/journal_ops.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Ops liquidadas do journal para o aprendizado par×hora (itens 3+10). [com teste na suite]
- `engine/data/latencia_medicao.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Medicao de latencia do caminho de compra (item 13 rev4, fase A). [com teste na suite]
- `engine/data/multi_par_politica.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Politica multi-par por borda (item 1 rev4) + regra de pernas (item 16). [com teste na suite]
- `engine/data/par_hora_bloqueio.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Bloqueio par×hora por desempenho (item 3 rev4): bloqueia SOMENTE com n>=30 liquidadas e acerto < breakeven - 2pp; regra TIGHTEN-ONLY (nunca  [com teste na suite]
- `engine/data/payout_peso.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Payout como peso (item 4 rev4): breakeven = 1/payout + 3pp; fator de peso limitado a [0.80; 1.25]. [com teste na suite]
- `engine/data/peso_regime.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Peso por regime de mercado (item 17). [com teste na suite]
- `engine/data/peso_scorecard.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Peso ativo do scorecard por par (item 5, ligacao do contrato #143). [com teste na suite]
- `engine/data/plano_borda.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Plano por borda (ligacao 3B): combina a politica multi-par (item 1+16) com a cadeia do stake (itens 2/9/10/15) e devolve, por contrato, o qu [com teste na suite]
- `engine/data/revisao_semanal.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Revisao automatica semanal (item 19 rev4): relatorio de domingo com resultados e SUGESTOES para o dono aprovar. [com teste na suite]
- `engine/data/sombra_estado.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Persistencia do estado de SOMBRA do 3B (regra 20): par×hora (item 3) e, no futuro, demais decisoes em observacao. [com teste na suite]
- `engine/jobs/rss_recovery.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Recuperação local da ingestão RSS: classificação de crash, quarentena e retenção. [com teste na suite]
- `engine/ops/ciclo_preso.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Vigia de ciclo preso (ordem do usuario 30/11: watchdog que registra ciclo preso, sem derrubar nada). [com teste na suite]
- `engine/ops/flags_update1.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Flags do 1o update (3B) — leitura estrita com default do BUILD. [com teste na suite]
- `engine/relay/resource_guard.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Autovigilância da ponte: amostrada, não é hard cap do sistema. [com teste na suite]
- `engine/risk/stake_cadeia.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Cadeia do stake final (3B rev4: itens 2, 9, 10, 15 + Kelly limitado). [com teste na suite]
- `engine/storage/medidor_acerto.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Medidor de acerto por segmento (par, hora, direcao, agente) - SOMENTE LEITURA. [com teste na suite]
- `engine/storage/medidor_estatistica.py` — (a) util: ja ligado/alcancavel pelo consumidor real; Estatistica pura do medidor: intervalo de confianca (Wilson), break-even e conversoes de payout. [com teste na suite]

### funcao real, etapa propria (109)

- `engine/agents/directional_adapter.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Inert offline fixture adapter. [com teste na suite]
- `engine/agents/directional_scoreboard.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Pure OFFLINE replay over trusted normalized fixtures, never a provider adapter. [com teste na suite]
- `engine/agents/evidence_context.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Explicit local research context. [com teste na suite]
- `engine/agents/fixture_archive.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Independent fixture archives only. [com teste na suite]
- `engine/agents/memory_archive_index.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Leitura PAGINADA e bounded do archive mensal (contrato 4f05b8fa). [com teste na suite]
- `engine/agents/memory_capacity.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; P4: capacidade, backup/restauração testada, arquivo mensal e telemetria do ledger de memória. [com teste na suite]
- `engine/agents/memory_consolidation.py` — (a) util: ligado no ciclo noturno (memory_consolidation); P3 (fatia 1): consolidação diária versionada e point-in-time, SEM LLM. [com teste na suite]
- `engine/agents/memory_replay.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Replay temporal do scorecard sobre a memória (tarefa 139). [com teste na suite]
- `engine/agents/pipeline_trace.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Pure, bounded, OFFLINE fixture trace. [com teste na suite]
- `engine/agents/research_budget.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Deterministic baseline-priority quota ledger. [com teste na suite]
- `engine/agents/speech_balloons.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Balões de fala dos agentes para a futura UI (frente D). [com teste na suite]
- `engine/api/config_local.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; v22x35.1 (decisão registrada): Configuracao Inicial do app local - token Deriv DEMO direto no Credential Manager do Windows. [com teste na suite]
- `engine/api/continuo_readonly.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Rotas SOMENTE-LEITURA do runner CONTINUO (Driver 06:47, opcao B). [com teste na suite]
- `engine/api/forex_readonly.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Loopback display API only. [com teste na suite]
- `engine/api/main.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; API leve do painel, com consultas diretas ao SQLite. [com teste na suite]
- `engine/api/painel_estatico.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Painel estatico + rotas /api/* servidos pela propria FastAPI (f9s). [com teste na suite]
- `engine/api/painel_readonly.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; API SOMENTE-LEITURA do painel para ensaios (Driver 05:12, bloqueio 2). [com teste na suite]
- `engine/api/painel_readonly_main.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Ponto de entrada da API readonly do painel sob pythonw (Driver 05:53, smoke do host; regra decisão registrada: o launcher do teste e o MESMO [com teste na suite]
- `engine/api/primeiro_uso.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Primeiro uso: liga a Configuracao Inicial ao gate de provas (SetupState). [com teste na suite]
- `engine/api/private_server.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Private dashboard entry point. [com teste na suite]
- `engine/application/aplicador_contrato.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Aplicador por contrato (ligacao 3B): executa UM pedido de reserva do plano (engine.application.reserva_plano) pelo MESMO caminho atomico de  [com teste na suite]
- `engine/application/composer.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Partida do composer de producao em modo DEMO. [com teste na suite]
- `engine/application/drive_oauth.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Autorizacao OAuth do Google Drive (backup criptografado). [com teste na suite]
- `engine/application/forex_dedicated_demo_session.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Pin explícito de sessão DEMO dedicada para Deriv. [com teste na suite]
- `engine/application/forex_demo_buy_flag.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Flag de compra DEMO explícita, OFF por padrão; NÃO é autorização de compra, authority sempre 'none'; ligar exige payload de sessão válido co [com teste na suite]
- `engine/application/forex_demo_monitor_collectors.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Coletores do monitor aceite 5 (DEMO): backend /proc (Linux) e backend ctypes (Windows); stdlib puro, sem rede; mesma interface; sem segredos [com teste na suite]
- `engine/application/omni_app_bootstrap.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; v22x35.1 (decisão registrada, opcao a): bootstrap do app INSTALADO na host (HOST-LOCAL, Documents\OmniDayTrade, mesma conta DEMO de hoje). [com teste na suite]
- `engine/application/session_binding.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Validacao de CONSISTENCIA/SCHEMA do binding de sessao (preparatorio, puro, sem rede). [com teste na suite]
- `engine/application/sources_runner.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Runner READ-ONLY do fluxo de fontes pos-corte (ticks publicos -> writer -> velas locais). [com teste na suite]
- `engine/application/windows_credential.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; v22x351 (Driver 23/11 achado 2): Credential Manager do Windows via ctypes PURO (stdlib) - o token Deriv DEMO do dono fica SO no Credential M [com teste na suite]
- `engine/backtest/capture_confidence.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Avaliação causal e offline da confiança sobre candles capturados. [com teste na suite]
- `engine/backtest/collector_sqlite_harness.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Bounded read-only candle proxy replay; not a demo contract settlement. [com teste na suite]
- `engine/backtest/paper_rise_fall.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Offline-only semantic Rise/Fall paper ledger. [com teste na suite]
- `engine/backtest/runner.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Backtest OHLC com atraso de execução e custos simulados. [com teste na suite]
- `engine/backtest/team_comparison.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Backtest offline comparativo entre o debate antigo e o time completo. [com teste na suite]
- `engine/bridge/agent_view.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Pure versioned nine-agent view, PREPARATORY NOT WIRED. [com teste na suite]
- `engine/bridge/authenticated_ingress.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Preparatory LOCAL authentication adapter. [com teste na suite]
- `engine/bridge/deadline_transport.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Prepared-worker response deadline experiment. [com teste na suite]
- `engine/bridge/https_transport.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Transporte HTTPS para PollClient (fetch/post_acks) e envio de lote (batch). [com teste na suite]
- `engine/bridge/nonce_store.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Preparatory local SQLite replay ledger, NOT WIRED and not a hosted relay. [com teste na suite]
- `engine/bridge/pairing.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Pareamento presencial da ponte PC-nuvem (frente F) - lado PC, PURO. [com teste na suite]
- `engine/bridge/panel_display_age.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Pure OFFLINE fixture-bounded display projection. [com teste na suite]
- `engine/bridge/panel_receiver_fixture.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Pure receiver HARNESS state, not durable replay protection or authentication. [com teste na suite]
- `engine/bridge/panel_snapshot.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Versioned panel composition, PREPARATORY NOT WIRED. [com teste na suite]
- `engine/bridge/relay_ref.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Relay de REFERÊNCIA em memória (frente F, patch 5). [com teste na suite]
- `engine/bridge/snapshot_producer.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Offline v4 snapshot builder. [com teste na suite]
- `engine/bridge/telemetry.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Contrato de telemetria PC->nuvem para o painel (frente F, patch 4). [com teste na suite]
- `engine/coletor.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Entrypoint do coletor contínuo (a): python -m engine.coletor --data-dir PASTA Fiação REAL: engine.launcher.__main__.main(work=collector_work [com teste na suite]
- `engine/collector_work.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Ponte stop(threading.Event) -> asyncio para o coletor contínuo (fiação (a)). [com teste na suite]
- `engine/data/backfill.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Baixa histórico de candles da Deriv para o banco local. [com teste na suite]
- `engine/data/candle_import.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Strict, read-only import of portable collector OHLC captures. [com teste na suite]
- `engine/data/forex_public_catalog_process.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; One-shot catalog process owner. [com teste na suite]
- `engine/data/history_normalization.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Read-only CSV OHLC normalization. [com teste na suite]
- `engine/data/rate_calendars.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Official policy calendars, date-level research context, never precise blackout. [com teste na suite]
- `engine/data/rss_fixtures.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Fixtures for RSS engine tests - NO REAL DATA, offline XML only. [com teste na suite]
- `engine/data/tick_recorder.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Coleta contínua de ticks e persistência no SQLite. [com teste na suite]
- `engine/data/w3_selection_audit.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Auditoria de seleção wave3 - wrapper puro sobre select_instrument com reason detalhado. [com teste na suite]
- `engine/execution/buy_port.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; PROTOTIPO OFFLINE da BuyPort (delta 41). [com teste na suite]
- `engine/execution/intent_guard.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; PROTOTIPO OFFLINE do guard do DB da intent (lote 2). [com teste na suite]
- `engine/execution/open_prepare.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; PROPOSTA offline (lote 2, fases async): PREPARADOR fora do owner. [com teste na suite]
- `engine/execution/order_reconcile.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Classificador DIAGNOSTICO de ordens pos-crash: contratos ABERTOS no broker x tabela orders. [com teste na suite]
- `engine/execution/startup_read.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; PROPOSTA offline (lote 2): OP_STARTUP_READ ISOLADA. [com teste na suite]
- `engine/jobs/backup.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Job de backup/exportação do banco SQLite. [com teste na suite]
- `engine/jobs/ecosystem_health.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Local evidence-only readiness. [com teste na suite]
- `engine/jobs/fixture_execution_report.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Read-only reporting of T234 synthetic lifecycle evidence, never actual P&L. [com teste na suite]
- `engine/jobs/forex_public_smoke.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Bounded tokenless public smoke. [com teste na suite]
- `engine/jobs/hunter_shadow_rehearsal.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Ensaio finito offline do caçador em sombra (fase 0) — v2. [com teste na suite]
- `engine/jobs/macro_runtime.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Bounded public BCB/Selic research collector. [com teste na suite]
- `engine/jobs/paper_calibration_cycle.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Ciclo de calibração paper: decisão -> resultado proxy -> calibração medida. [com teste na suite]
- `engine/jobs/retencao.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Retenção de dados: apaga ticks antigos. [com teste na suite]
- `engine/jobs/rss_continuous.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Runner contínuo de RSS: encadeia rodadas limitadas do NewsRuntime até parada. [com teste na suite]
- `engine/launcher/__main__.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Ponto de entrada manual: python -m engine.launcher --data-dir PASTA. [com teste na suite]
- `engine/launcher/controller.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Controle do launcher: lógica pura e testável, sem GUI e sem rede. [com teste na suite]
- `engine/launcher/win_api.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; ctypes ABI declarations, testable without loading any Windows DLL. [com teste na suite]
- `engine/launcher/win_tray.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Bandeja do Windows via ctypes (stdlib; sem dependência nova). [com teste na suite]
- `engine/ops/backup.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; B4: backup criptografado AEAD com restore verificado. [com teste na suite]
- `engine/ops/backup_drive.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Upload do backup criptografado para o Google Drive via API. [com teste na suite]
- `engine/ops/backup_durable.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Publicação de backup com término abrupto de processo em mente (frente F, P4, rev. [com teste na suite]
- `engine/ops/backup_espaco.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Guarda de espaco do backup (sem apagar nada). [com teste na suite]
- `engine/ops/backup_fontes.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Fontes de aprendizado e historico para o backup cifrado (v22x37u). [com teste na suite]
- `engine/ops/backup_retention.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Retenção do backup: diário, mantém os últimos 30 dias. [com teste na suite]
- `engine/ops/backup_rotacao.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Rotacao do backup: mantem os ultimos 7 diarios + 4 semanais (v22x37u). [com teste na suite]
- `engine/ops/backup_rotacao_24h7d.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Rotacao 24 horarias + 7 diarias (decisão registrada). [com teste na suite]
- `engine/ops/backup_schedule.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Agendamento DIÁRIO do backup (decisão registrada FORA do repo). [com teste na suite]
- `engine/ops/backup_status.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Estado simples do backup para o painel (v22x37u). [com teste na suite]
- `engine/ops/buy_sentinel.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Sentinela "sem caminho de compra" do ensaio caçador (fase 0). [com teste na suite]
- `engine/ops/coleta_publica_deriv.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; PUBLIC DATA-ONLY. [com teste na suite]
- `engine/ops/coleta_publica_escada.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Escada de recusas de sessao DURAVEL para o coletor standalone v3_5. [com teste na suite]
- `engine/ops/coleta_universo.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Coletor PUBLICO do universo forex (pacote 6, prioridade 1). [com teste na suite]
- `engine/ops/coletor_fontes.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Coletor agendado das fontes APROVADAS (offline/demo, fila local). [com teste na suite]
- `engine/ops/first_use_flow.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Fluxo de primeiro uso: cada etapa só vira "ok" com PROVA DO OBJETIVO. [com teste na suite]
- `engine/ops/health_alert.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; B4: health alert com cooldown. [com teste na suite]
- `engine/ops/http_fetchers.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Fetchers HTTP reais para o coletor (item b). [com teste na suite]
- `engine/ops/setup_checks.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Diagnósticos OFFLINE das etapas do primeiro uso (backend, sem UI, sem rede). [com teste na suite]
- `engine/ops/setup_state.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Estado de configuração do "primeiro uso" (backend offline, sem UI). [com teste na suite]
- `engine/ops/sql_allowlist.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Allowlist SQL por fase via sqlite3 authorizer (ensaio caçador fase 0). [com teste na suite]
- `engine/ops/supervisor.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; B4: máquina de estados de supervisão, NÃO deploy em produção. [com teste na suite]
- `engine/ops/verified_demo_readonly.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Legacy VRTC DEMO verification, read-only balance/proposal. [com teste na suite]
- `engine/relay/browser_fallback_guard.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Offline safety boundary for a future embedded browser. [com teste na suite]
- `engine/relay/guarded_runner.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Trabalho async com latch síncrono e cancelamento limitado; sem processos filhos. [com teste na suite]
- `engine/relay/public_capture.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Coletor público somente-leitura de candles da Deriv (público, sem token). [com teste na suite]
- `engine/reporting.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Relatório periódico (ex.: 8h) — síntese curta em português para WhatsApp. [com teste na suite]
- `engine/risk/forex_strict_database.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Explicit new DEMO risk DB provisioning and strict restart, no host wiring. [com teste na suite]
- `engine/storage/continuo_status.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Leitor SOMENTE-LEITURA dos registros REAIS do runner continuo (Driver 06:47, contrato do painel; decisao do Driver via parent 07:00: opcao B [com teste na suite]
- `engine/storage/forex_status.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Bounded read-only journal projection for eleven Forex roles. [com teste na suite]
- `engine/ui/homologacao.py` — (a) util: ativo via script/ferramenta/entrada manual pelo consumidor real; Homologacao OFFLINE do servidor WS da UI. [com teste na suite]
- `engine/ui/protocol.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Protocolo UI<->motor (baseado na proposta CONTRATO-DADOS.md v1 da Frente G; campos ainda a confirmar com a G). [com teste na suite]
- `engine/ui/ws_adapter.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Adapter do servidor WS para o Lifecycle (somente 127.0.0.1, read-only de estado). [com teste na suite]
- `engine/ui/ws_server.py` — (a) util preparado: sem consumidor seguro hoje (bridge/UI/compra/setup/memoria); ligar na etapa propria com teste, nao as cegas; Servidor WebSocket local (somente 127.0.0.1). [com teste na suite]

### lixo candidato (so lista, nao apagar sem conferir) (29)

- `engine/agents/forex_candle_shadow_settlement.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Pure candle shadow settlement for forex. [com teste na suite]
- `engine/agents/forex_shadow_baselines.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Pure baseline planners for forex shadow mode. [com teste na suite]
- `engine/application/forex_collection_materializer.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Observed directional collection -> existing signal/decision/journal, NO_BUY. [com teste na suite]
- `engine/application/forex_observed_cycle.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Persistent NO_BUY cycle observations. [com teste na suite]
- `engine/data/cftc_legacy_transform.py` — (b) duplicado/substituido por engine/data/cot_semanal.py, que ja alimenta a fonte COT viva; CFTC Legacy Futures Only transformer — OFFLINE ONLY. [com teste na suite]
- `engine/data/dtrader_capture.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Date+Time OHLC capture audit. [com teste na suite]
- `engine/data/extra_data_adapters.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Bounded typed public-data adapters, disabled until host explicitly selects. [com teste na suite]
- `engine/data/fontes_trilhob.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Trilho B2: parser puro da fonte publica CBOE VIX. [com teste na suite]
- `engine/data/forex_news_capture_audit.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Recheck existing local news evidence for NO_BUY capture, never trading grants. [com teste na suite]
- `engine/data/forex_observed_calendar.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Local calendar ingress receipt, NO_BUY. [com teste na suite]
- `engine/data/forex_observed_context.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Explicit NO_BUY packet source composition, no transport or source grant. [com teste na suite]
- `engine/data/forex_observed_feed.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; NO_BUY feed observer. [com teste na suite]
- `engine/data/forex_observed_usd.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Local five-pair USD PROXY input observer, NO_BUY and no network provider. [com teste na suite]
- `engine/data/forex_prepared_context.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Host-injected source refresh. [com teste na suite]
- `engine/data/forex_proposal_transport.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Read-only demo proposal transport for Deriv forex. [com teste na suite]
- `engine/data/forex_public_catalog_receipt.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Pure OFFLINE_TEST_BYTES receipt. [com teste na suite]
- `engine/data/forex_universe_contract.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Inert bounded parser for CURRENT Deriv public active_symbols schema. [com teste na suite]
- `engine/data/macro_collector.py` — (b) duplicado/substituido pelo feed ForexFactory (calendario/impacto no Tokei e news); BCB/IBGE fora da decisao (sem par BRL); Coletores macro read-only: BCB SGS, IBGE SIDRA, BLS v1. [com teste na suite]
- `engine/data/public_research_contract.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Prepared larger public-history contract. [com teste na suite]
- `engine/jobs/forex_context_demo.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Explicit finite DEMO/NO_BUY composition. [com teste na suite]
- `engine/jobs/forex_demo_host.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Finite isolated DEMO analysis host. [com teste na suite]
- `engine/jobs/forex_shadow_queue.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Durable SQLite queue for forex candle shadow settlements. [com teste na suite]
- `engine/jobs/local_ecosystem_cycle.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Finite local collector/queue/context composition. [com teste na suite]
- `engine/jobs/metric_context_cycle.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Ciclo de contexto de métricas (preparação da trilha paper/motor): drena a fila local da ponte (push_evidence do coletor), valida assinatura/ [com teste na suite]
- `engine/signals/volume_profile.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Perfil de volume OHLCV aproximado, somente sombra e sem ordens. [com teste na suite]
- `engine/signals/vwap.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; VWAP intradiário com bandas de desvio padrão ponderado por volume. [com teste na suite]
- `engine/stats/history.py` — (b) duplicado/substituido pelo estudo de base por par/hora/regime dos agentes (Azathoth/base offline); Cálculo offline de estatísticas por regime e situações semelhantes. [com teste na suite]
- `engine/storage/forex_demo_state.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Read-only restored DEMO host history, not live broker state or prompt memory. [com teste na suite]
- `engine/storage/forex_shadow_json_export.py` — (c) lixo candidato: legado parado sem consumidor vivo; caminho atual e o pipeline forex/multi-par; nao apagar sem revisao do dono; Exportação explícita do outbox DEMO para espelho JSON, sem ack nem ordens. [com teste na suite]

Total de linhas classificadas: 170.
## Atualizacao pos-35/35 (snapshot atual, nada apagado)

Inventario regenerado por `scripts/inventario_modulos.py` e conferido por
`scripts/checa_modulos.py`: **359 modulos engine, 223 alcancaveis das 3
raizes, 136 sem import alcancavel**. A lista conhecida
(`docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt`) bate exatamente com os 136.

Diferenca para a classificacao historica acima (6 nomes):

- Entraram na lista sem-import das 3 raizes, mas sao **ativos fora das
  raizes** pelo painel local, com teste: `engine/api/atualizacao.py`
  (atualizacao 1 clique) e `engine/ops/config_export.py`
  (exportar/importar configuracao cifrada). Classe (a) util ligado.
- Sairam da lista por ligacao real posterior:
  `engine/agents/memory_archive_index.py`,
  `engine/agents/memory_capacity.py`,
  `engine/agents/memory_consolidation.py` (ciclo noturno) e
  `engine/ops/backup_durable.py`. Classe (a) util ligado.

Classes mecanicas atuais dos 136: ativo via script 33, faltando
ligacao 71, ferramenta 18, incompleto 14. Os **29 lixo candidatos**
seguem somente lista para conferencia do dono, modulo a modulo;
nenhum modulo ou arquivo foi apagado. Modulos com funcao real sem
consumidor seguro (bridge/UI/compra/setup/memoria) ficam preparados
com teste e so ligam em etapa propria com consumidor real, nunca as
cegas. Remocao de qualquer item exige revisao do dono desta lista.

## Frente 3: entrypoints vivos na trava (primeiro lote)

Ordem do dono substitui a regra de nao apagar: ligar os de funcao real
(ou provar ja alcancaveis via entrypoint real e corrigir a classificacao)
e remover o lixo com lista final documentada, fatiando por subsistema.

### Ja existia, so registrou referencia (30 sairam da lista: 136 -> 106)

As 3 raizes antigas da trava so cobriam o motor. Painel, bootstrap e
backup diario ja eram lancados em producao (ops/painel/omni-tray.ps1 a
partir de installer/Iniciar-Omni.bat, ops/painel/iniciar-painel.ps1,
ops/painel/omni-backup-task.ps1, installer/build_payload.ps1) mas nao
estavam em RAIZES de scripts/checa_modulos.py. Com os 3 entrypoints
registrados, 30 modulos provaram ja alcancaveis (27 dos 110 de funcao
real, atualizacao/config_export que entraram depois da classificacao, e
1 do lixo):

- `engine/agents/speech_balloons.py`
- `engine/api/atualizacao.py`
- `engine/api/config_local.py`
- `engine/api/continuo_readonly.py`
- `engine/api/forex_readonly.py`
- `engine/api/main.py`
- `engine/api/painel_estatico.py`
- `engine/api/painel_readonly.py`
- `engine/api/painel_readonly_main.py`
- `engine/api/primeiro_uso.py`
- `engine/application/drive_oauth.py`
- `engine/application/omni_app_bootstrap.py`
- `engine/application/windows_credential.py`
- `engine/ops/backup.py`
- `engine/ops/backup_drive.py`
- `engine/ops/backup_espaco.py`
- `engine/ops/backup_retention.py`
- `engine/ops/backup_rotacao.py`
- `engine/ops/backup_rotacao_24h7d.py`
- `engine/ops/backup_schedule.py`
- `engine/ops/backup_status.py`
- `engine/ops/config_export.py`
- `engine/ops/first_use_flow.py`
- `engine/ops/health_alert.py`
- `engine/ops/setup_checks.py`
- `engine/ops/setup_state.py`
- `engine/reporting.py`
- `engine/storage/continuo_status.py`
- `engine/storage/forex_demo_state.py`
- `engine/storage/forex_status.py`

Correcao de classificacao: `engine/storage/forex_demo_state.py` NAO e
lixo nem legado parado: e importado por api/main, api/forex_readonly e
api/painel_estatico, vivos via painel. Saiu de docs/MODULOS_LEGADO.txt
(26 -> 25). Nenhum modulo foi apagado neste lote; nenhum codigo de
motor/painel mudou, so a trava, as listas e o inventario regenerado.

### Restante real (106 = 78 funcao real + 28 lixo candidato)

Por subsistema: data 23, jobs 14, bridge 12, ops 10, agents 9,
application 9, backtest 5, execution 5, launcher 4, ui 4, relay 3,
signals 2, api/coletor/collector_work/risk/stats/storage 1 cada.
Proximos lotes, um PR por subsistema, sem fingir ligacao: (1) lixo de
cluster fechado (so importado por outro lixo + testes) removido com os
testes dele e contagem JUnit documentada; (2) ferramentas com entrada
propria/script operacional registradas como ferramenta, nao como vivo;
(3) clusters MANTER PREPARADO (bridge, execution, ui) so ligam com
consumidor real desenhado, nao com import artificial. Cuidado provado
na auditoria: parte do lixo e dependencia de modulo real
(fontes_trilhob via ops/coletor_fontes, forex_public_catalog_receipt/
universe via data/forex_public_catalog_process, forex_demo_host via
jobs/forex_public_smoke) e nao pode ser apagada sem tratar o consumidor.

## Frente 3 lote 2: ferramenta registrada + lixo de cluster fechado removido

Base: lote 1 (106 = 78 funcao real + 28 lixo candidato). Ordem do dono:
remover o lixo com lista final documentada, registrar ferramenta com
entrada propria, ligar funcao real onde ha consumidor real, sem import
artificial. Resultado: **341 modulos engine = 254 alcancaveis das
raizes vivas + 49 alcancaveis so por ferramenta + 38 sem import**
(106 -> 38 na lista de conhecidos).

### Ferramenta com entrada propria registrada (49, nao e vivo)

`RAIZES_FERRAMENTA` em `scripts/checa_modulos.py`: 16 scripts
operacionais/manuais com `__main__` e 14 modulos engine com `__main__`
proprio (`python -m`); teste da trava exige arquivo existente com
`__main__` em cada raiz. Alcancaveis so por elas: 49 modulos -- 45 dos
78 de funcao real (o consumidor real deles e a ferramenta, nao o
motor) e 4 que estavam como lixo candidato mas sao dependencia de
ferramenta e FICAM, reclassificados: `engine/data/fontes_trilhob.py` e
`engine/data/extra_data_adapters.py` (via `scripts/run_coletor.py` ->
`engine/ops/coletor_fontes.py`), `engine/data/forex_public_catalog_receipt.py`
e `engine/data/forex_universe_contract.py` (via
`scripts/forex_public_catalog_once.py` ->
`engine/data/forex_public_catalog_process.py`). Nenhum codigo de motor
mudou; nenhum import novo foi criado.

### Lixo de cluster fechado REMOVIDO (19, lista final)

Provado por grafo de imports (AST, engine+scripts+tests+installer+
analysis+evidence) e busca de referencia textual: cada um so era
importado por outro lixo do cluster e/ou testes, sem consumidor vivo,
de ferramenta ou de script. Removidos com os testes exclusivos:

- `engine/application/forex_collection_materializer.py`
- `engine/application/forex_observed_cycle.py`
- `engine/data/cftc_legacy_transform.py` (coberto por cot_semanal)
- `engine/data/dtrader_capture.py`
- `engine/data/forex_news_capture_audit.py`
- `engine/data/forex_observed_calendar.py`
- `engine/data/forex_observed_context.py`
- `engine/data/forex_observed_feed.py`
- `engine/data/forex_observed_usd.py`
- `engine/data/forex_prepared_context.py`
- `engine/data/forex_proposal_transport.py`
- `engine/data/macro_collector.py` (coberto; BCB/IBGE fora da decisao)
- `engine/data/public_research_contract.py`
- `engine/jobs/forex_context_demo.py`
- `engine/jobs/local_ecosystem_cycle.py` (saiu tambem dos ENTRYPOINTS
  do manifest portable, que era o unico consumidor estatico)
- `engine/jobs/metric_context_cycle.py`
- `engine/signals/volume_profile.py`
- `engine/signals/vwap.py`
- `engine/stats/history.py` (coberto pelo estudo de base dos agentes)

Testes: 27 arquivos exclusivos do cluster apagados e funcoes
dependentes removidas dos arquivos mistos (o resto de cada arquivo
misto ficou, incl. lint AST do v22b adaptado sem o materializer).
**465 nodeids removidos** (coleta antes/depois nos arquivos afetados:
667 -> 202), todos retirados de `scripts/nodeids_baseline.lst` na
mesma mudanca, nenhum skip entre eles; +2 testes novos na trava de
ferramentas. Tabelas SQLite legadas (cftc_legacy, forex_news_capture,
dtrader_captures) NAO foram tocadas: dado existente fica, so o modulo
saiu. Docs historicos que citam os removidos ficam como registro.

### Restante real (38 = 33 funcao real + 5 lixo preso), sem fingir

- 33 de funcao real preparada sem consumidor seguro hoje (bridge 11,
  execution 5, agents 3, application 4, backtest 2, data 2, jobs 2,
  ops 2, relay 1, ui 1): ligar qualquer um exige desenhar o consumidor
  (bridge/UI/compra/setup/memoria), nao import artificial. Nao foram
  ligados neste lote.
- 5 do cluster do host DEMO legado (`forex_demo_host`,
  `forex_shadow_queue`, `forex_candle_shadow_settlement`,
  `forex_shadow_baselines`, `forex_shadow_json_export`): NAO e cluster
  fechado -- `forex_public_smoke` (funcao real preparada) importa o
  host, e o exporter JSON e o callable que o host exige quando
  `operation_json_enabled`. Remover exige decidir o destino do smoke;
  ficam em `docs/MODULOS_LEGADO.txt` (25 -> 5).

## Frente 3 lote 3: consumidor real minimo, preparado registrado, smoke decidido

Base: lote 2 (38 = 33 funcao real preparada + 5 lixo preso ao smoke).
Ordem do dono: desenhar consumidor real minimo seguro para os 33 ou
reclassificar ferramenta/preparado com decisao documentada, sem import
artificial; decidir o smoke e remover/manter os 5 legado com lista
final. Resultado honesto: **333 modulos engine = 254 alcancaveis das
raizes vivas + 51 alcancaveis so por ferramenta + 28 sem import
preparados registrados** (38 -> 28 na lista de conhecidos; nenhum
preparado e contado como vivo ou ferramenta).

### Consumidor real minimo ligado (2 dos 33, via ferramenta)

- `engine/ui/ws_adapter.py`: a homologacao offline
  (`engine/ui/homologacao.py`, ferramenta com entrada propria) sobe e
  para o servidor WS pelo `WsServerAdapter` do Lifecycle, em vez de
  `serve()`/`close()` soltos; o checklist ganhou o item de parada
  confirmada (`stopped()`). Sem rede externa, loopback, DB descartavel.
- `engine/agents/memory_replay.py`: `scripts/replay_scorecard.py`
  (ferramenta manual registrada em RAIZES_FERRAMENTA) le decisoes
  liquidadas DEMO pelo mesmo carregador somente-leitura do runner
  (`decisoes_scorecard`) e recalcula o scorecard em cortes temporais
  sem lookahead, JSON agregado em stdout, sem contract_id, sem
  escrita, sem rede, conta fixa DEMO.

### Ferramenta de teste movida para tests/ (2 dos 33)

- `engine/data/rss_fixtures.py` -> `tests/rss_fixtures.py` e
  `engine/jobs/fixture_execution_report.py` ->
  `tests/fixture_execution_report.py`: os unicos consumidores eram
  testes; fixture nao e modulo do motor. Importadores atualizados,
  nenhum nodeid mudou por isso.

### Smoke decidido: REMOVIDO com os 5 legado (lista final, 6)

`engine/jobs/forex_public_smoke.py` nao tinha entrypoint, script nem
chamador de producao (so testes): o chamador teria de injetar o
transporte, o modelo era fake, os pares eram os 3 fixos da estreia e
a janela era um ensaio manual de 20-35 min. O caminho atual cobre a
funcao: runner continuo de 25 pares (vivo) e coleta publica registrada
como ferramenta. Sem consumidor real para desenhar sem fingir, o smoke
sai e destrava o cluster do host DEMO legado, removido junto:

- `engine/jobs/forex_public_smoke.py` (decisao deste lote)
- `engine/jobs/forex_demo_host.py`
- `engine/jobs/forex_shadow_queue.py`
- `engine/agents/forex_candle_shadow_settlement.py`
- `engine/agents/forex_shadow_baselines.py`
- `engine/storage/forex_shadow_json_export.py`

`docs/MODULOS_LEGADO.txt` zerou (5 -> 0). Tabelas SQLite legadas
(`forex_shadow_pending`/`forex_shadow_outbox`) NAO foram tocadas:
historico ja gravado continua legivel pelo painel via
`engine/storage/forex_demo_state.py` (vivo), cujo teste passou a
semear as tabelas direto, sem host/fila. Testes mistos perderam so a
parte do cluster (stake injecao/propagacao, aceite 4, feed 25 pares,
acceptance mocks, resource compat); o resto ficou.

### Preparado registrado com gatilho (28 restantes, sem fingir)

Os 28 que sobraram nao tem consumidor seguro hoje e ligar qualquer um
exige a frente dona do gatilho, nao import artificial. Cada um tem
cluster + gatilho concreto em `docs/MODULOS_PREPARADOS.txt`, validado
pela trava (`scripts/checa_modulos.py`): conhecido sem decisao falha;
registro velho (modulo ja vivo/ferramenta ou fora da lista) falha.
Clusters: bridge-nuvem 11, execution-compra 6 (incl. session_binding),
application-composicao 3, agents-pesquisa 2, backtest-offline 2,
ops-supervisao 2, data-selecao 1, relay-browser 1. Exemplos de
gatilho: bridge so com relay hospedado + painel nuvem decididos;
execution so com redesenho do caminho de compra aprovado e provado em
replay/DEMO; order_reconcile so com produtor real de portfolio do
broker (formato hoje hipotese). Preparado continua sem import: a
contagem nao esconde isso.

### Testes / JUnit

- 8 arquivos de teste exclusivos do cluster removidos e funcoes do
  cluster removidas dos mistos: **289 nodeids removidos**, todos
  retirados de `scripts/nodeids_baseline.lst` na mesma mudanca;
  **4 nodeids novos** (2 da trava de preparados, 2 da ferramenta de
  replay). Coleta nos arquivos afetados: 429 -> 144. Delta JUnit
  esperado: **-285 casos, B=0, skips -1** (o teste pulado do PAIRS do
  host em test_248_feed_25_pares saiu com o host) -- conferir no CI
  oficial antes do squash (rito: uma CI por vez, na ordem; esta PR so
  entra apos a do lote 2).
- Nenhum codigo do caminho vivo de compra/painel mudou: homologacao
  (ferramenta offline), script diagnostico novo, trava/inventario e
  docs/listas.

Pos-merge da main (item 2) e juncao dos lotes 2+3 num PR so do item 3:
`analise_continua` e `analise_continua_runner` alcancaveis das raizes
vivas; inventario regenerado: **335 modulos = 257 vivos + 50 so por
ferramenta + 28 sem import preparados registrados** (21 faltando
ligacao + 4 incompleto + 3 ferramenta mecanica); lista de conhecidos
com 28, sem divergencia do calculo.
