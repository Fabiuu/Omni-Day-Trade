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
- `engine/application/votacao_paralela_borda.py` — faltando ligacao; MANTER PREPARADO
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
