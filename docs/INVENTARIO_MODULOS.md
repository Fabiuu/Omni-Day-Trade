# Inventario de modulos engine (gerado do codigo)

Gerado por `python scripts/inventario_modulos.py --out docs/INVENTARIO_MODULOS.md`; reproduzivel, so leitura (AST). Raizes de alcance: scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py, scripts/news_runtime_service.py.

Classe abaixo e MECANICA (heuristica, HIPOTESE). As classes A..E do docs/MAPA_MODULOS.md sao decisao do dono; esta tabela e a evidencia.

- modulos engine: 351; alcancaveis das raizes: 198; sem import alcancavel: 153.

## Modulos sem import alcancavel

| Modulo | Linhas | Classe mecanica | Evidencia | Importam (prod) | Importam (testes) | Citado em ops/doc |
|---|---|---|---|---|---|---|
| engine/agents/directional_adapter.py | 473 | ativo via script | importado por scripts/forex_offline_rehearsal.py | 3 | 4 | 0 |
| engine/agents/directional_scoreboard.py | 315 | ativo via script | importado por scripts/forex_offline_rehearsal.py | 4 | 4 | 0 |
| engine/agents/evidence_context.py | 32 | faltando ligacao | so testes importam | 0 | 2 | 2 |
| engine/agents/fixture_archive.py | 528 | ativo via script | importado por scripts/forex_offline_rehearsal.py | 1 | 2 | 0 |
| engine/agents/forex_candle_shadow_settlement.py | 112 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_demo_host.py, engine/jobs/forex_shadow_queue.py | 2 | 1 | 2 |
| engine/agents/forex_shadow_baselines.py | 109 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/agents/forex_candle_shadow_settlement.py, engine/jobs/forex_demo_host.py | 3 | 2 | 2 |
| engine/agents/memory_archive_index.py | 467 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/agents/memory_capacity.py | 438 | faltando ligacao | so outros sem-import importam: engine/agents/memory_archive_index.py | 1 | 7 | 1 |
| engine/agents/memory_consolidation.py | 354 | faltando ligacao | so testes importam | 0 | 3 | 1 |
| engine/agents/memory_replay.py | 68 | ferramenta | citado em ops/doc | 0 | 1 | 2 |
| engine/agents/pipeline_trace.py | 530 | ativo via script | importado por scripts/forex_offline_rehearsal.py | 2 | 3 | 0 |
| engine/agents/research_budget.py | 391 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/agents/speech_balloons.py | 60 | incompleto | so testes importam | 0 | 1 | 1 |
| engine/api/config_local.py | 444 | incompleto | so outros sem-import importam: engine/api/painel_readonly.py, engine/application/omni_app_bootstrap.py | 2 | 6 | 2 |
| engine/api/continuo_readonly.py | 120 | faltando ligacao | so outros sem-import importam: engine/api/painel_readonly.py | 1 | 2 | 2 |
| engine/api/forex_readonly.py | 34 | faltando ligacao | so outros sem-import importam: engine/api/painel_readonly.py | 1 | 2 | 1 |
| engine/api/main.py | 563 | ativo via script | importado por scripts/preview_shadow.py | 3 | 15 | 14 |
| engine/api/painel_estatico.py | 353 | incompleto | so outros sem-import importam: engine/api/painel_readonly.py | 1 | 11 | 2 |
| engine/api/painel_readonly.py | 155 | incompleto | so outros sem-import importam: engine/api/painel_readonly_main.py | 1 | 7 | 8 |
| engine/api/painel_readonly_main.py | 102 | ferramenta | entrada propria | 0 | 2 | 5 |
| engine/api/primeiro_uso.py | 126 | faltando ligacao | so outros sem-import importam: engine/api/config_local.py | 1 | 0 | 1 |
| engine/api/private_server.py | 47 | ferramenta | entrada propria | 0 | 1 | 1 |
| engine/application/aplicador_contrato.py | 88 | faltando ligacao | so testes importam | 0 | 3 | 1 |
| engine/application/composer.py | 175 | faltando ligacao | so testes importam | 0 | 6 | 3 |
| engine/application/drive_oauth.py | 87 | faltando ligacao | so outros sem-import importam: engine/api/config_local.py, engine/ops/backup_drive.py | 2 | 2 | 2 |
| engine/application/forex_collection_materializer.py | 149 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_context_demo.py | 1 | 3 | 2 |
| engine/application/forex_dedicated_demo_session.py | 123 | ativo via script | importado por scripts/aceite_2_harness.py, scripts/aceite_3_harness.py | 3 | 3 | 0 |
| engine/application/forex_demo_buy_flag.py | 72 | ativo via script | importado por scripts/aceite_3_harness.py | 1 | 2 | 0 |
| engine/application/forex_demo_monitor_collectors.py | 191 | ativo via script | importado por scripts/aceite_5_monitor.py | 1 | 1 | 1 |
| engine/application/forex_observed_cycle.py | 108 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_context_demo.py | 1 | 1 | 2 |
| engine/application/omni_app_bootstrap.py | 199 | ferramenta | entrada propria | 0 | 4 | 5 |
| engine/application/par_hora_sombra_ciclo.py | 59 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/application/session_binding.py | 76 | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py | 1 | 2 | 2 |
| engine/application/sources_runner.py | 125 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/application/windows_credential.py | 120 | ativo via script | importado por installer/guarda_token_repo.py, installer/update_inplace.py | 9 | 7 | 0 |
| engine/backtest/capture_confidence.py | 256 | ativo via script | importado por scripts/validate_capture.py | 1 | 1 | 1 |
| engine/backtest/collector_sqlite_harness.py | 50 | ferramenta | citado em ops/doc | 0 | 1 | 3 |
| engine/backtest/paper_rise_fall.py | 116 | faltando ligacao | so testes importam | 0 | 2 | 2 |
| engine/backtest/runner.py | 162 | faltando ligacao | importado fora da lista por engine/backtest/__init__.py | 3 | 1 | 3 |
| engine/backtest/team_comparison.py | 400 | ferramenta | entrada propria | 0 | 2 | 2 |
| engine/bridge/agent_view.py | 114 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_display_age.py, engine/bridge/panel_snapshot.py | 2 | 4 | 1 |
| engine/bridge/authenticated_ingress.py | 123 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/bridge/deadline_transport.py | 218 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/bridge/https_transport.py | 452 | incompleto | so outros sem-import importam: engine/bridge/authenticated_ingress.py, engine/bridge/deadline_transport.py | 2 | 3 | 1 |
| engine/bridge/nonce_store.py | 145 | faltando ligacao | so outros sem-import importam: engine/bridge/authenticated_ingress.py | 1 | 2 | 2 |
| engine/bridge/pairing.py | 669 | ferramenta | entrada propria | 0 | 1 | 1 |
| engine/bridge/panel_display_age.py | 238 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_receiver_fixture.py | 1 | 2 | 1 |
| engine/bridge/panel_receiver_fixture.py | 237 | ferramenta | citado em ops/doc | 0 | 1 | 1 |
| engine/bridge/panel_snapshot.py | 80 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_display_age.py, engine/bridge/panel_receiver_fixture.py | 2 | 3 | 1 |
| engine/bridge/relay_ref.py | 97 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/bridge/snapshot_producer.py | 264 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_snapshot.py | 1 | 2 | 1 |
| engine/bridge/telemetry.py | 646 | incompleto | so outros sem-import importam: engine/bridge/panel_snapshot.py, engine/bridge/relay_ref.py | 3 | 5 | 3 |
| engine/coletor.py | 52 | ferramenta | entrada propria | 0 | 4 | 3 |
| engine/collector_work.py | 185 | incompleto | so outros sem-import importam: engine/coletor.py | 1 | 3 | 2 |
| engine/data/backfill.py | 58 | ferramenta | entrada propria | 0 | 0 | 1 |
| engine/data/candle_import.py | 209 | ativo via script | importado por scripts/validate_capture.py | 1 | 2 | 2 |
| engine/data/cftc_legacy_transform.py | 487 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/data/dtrader_capture.py | 56 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 1 | 2 |
| engine/data/extra_data_adapters.py | 60 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/data/fontes_trilhob.py | 1 | 2 | 2 |
| engine/data/fontes_trilhob.py | 171 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/ops/coletor_fontes.py | 1 | 2 | 2 |
| engine/data/forex_news_capture_audit.py | 50 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/application/forex_collection_materializer.py | 1 | 1 | 2 |
| engine/data/forex_observed_calendar.py | 125 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/application/forex_collection_materializer.py | 1 | 2 | 2 |
| engine/data/forex_observed_context.py | 94 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/application/forex_collection_materializer.py | 1 | 1 | 2 |
| engine/data/forex_observed_feed.py | 120 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/data/forex_observed_context.py | 1 | 2 | 2 |
| engine/data/forex_observed_usd.py | 115 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/application/forex_collection_materializer.py | 1 | 1 | 2 |
| engine/data/forex_prepared_context.py | 60 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 1 | 2 |
| engine/data/forex_proposal_transport.py | 401 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 3 | 3 |
| engine/data/forex_public_catalog_process.py | 360 | ativo via script | importado por scripts/forex_public_catalog_once.py | 1 | 2 | 2 |
| engine/data/forex_public_catalog_receipt.py | 208 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/data/forex_public_catalog_process.py | 1 | 1 | 2 |
| engine/data/forex_universe_contract.py | 112 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/data/forex_public_catalog_receipt.py | 1 | 1 | 2 |
| engine/data/history_normalization.py | 99 | ativo via script | importado por scripts/normalize_history_csv.py | 2 | 1 | 0 |
| engine/data/journal_ops.py | 56 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/data/macro_collector.py | 515 | faltando ligacao | so testes importam | 0 | 1 | 4 |
| engine/data/par_hora_bloqueio.py | 96 | faltando ligacao | so outros sem-import importam: engine/application/par_hora_sombra_ciclo.py, engine/data/sombra_estado.py | 2 | 2 | 1 |
| engine/data/payout_peso.py | 80 | faltando ligacao | so testes importam | 0 | 2 | 1 |
| engine/data/peso_regime.py | 275 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/data/peso_scorecard.py | 235 | faltando ligacao | so testes importam | 0 | 2 | 1 |
| engine/data/public_research_contract.py | 35 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 1 | 2 |
| engine/data/rate_calendars.py | 86 | ativo via script | importado por scripts/normalize_rate_calendar.py | 1 | 1 | 0 |
| engine/data/rss_connector.py | 851 | faltando ligacao | so testes importam | 0 | 3 | 3 |
| engine/data/rss_fixtures.py | 382 | ferramenta | nome de ferramenta/fixture | 0 | 3 | 0 |
| engine/data/sombra_estado.py | 93 | faltando ligacao | so outros sem-import importam: engine/application/par_hora_sombra_ciclo.py | 1 | 1 | 1 |
| engine/data/tick_recorder.py | 369 | incompleto | so outros sem-import importam: engine/collector_work.py | 1 | 7 | 5 |
| engine/data/w3_selection_audit.py | 67 | ferramenta | citado em ops/doc | 0 | 3 | 1 |
| engine/execution/buy_port.py | 768 | incompleto | so testes importam | 0 | 7 | 3 |
| engine/execution/intent_guard.py | 225 | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py, engine/execution/open_prepare.py | 3 | 3 | 1 |
| engine/execution/open_prepare.py | 109 | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py | 1 | 1 | 1 |
| engine/execution/order_reconcile.py | 223 | incompleto | so testes importam | 0 | 1 | 1 |
| engine/execution/startup_read.py | 342 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/jobs/backup.py | 403 | incompleto | so outros sem-import importam: engine/jobs/forex_demo_host.py | 1 | 6 | 5 |
| engine/jobs/ecosystem_health.py | 53 | ativo via script | importado por scripts/ecosystem_health.py | 1 | 1 | 1 |
| engine/jobs/fixture_execution_report.py | 32 | ferramenta | nome de ferramenta/fixture | 0 | 1 | 0 |
| engine/jobs/forex_context_demo.py | 49 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 11 | 2 |
| engine/jobs/forex_demo_host.py | 660 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_context_demo.py, engine/jobs/forex_public_smoke.py | 2 | 12 | 4 |
| engine/jobs/forex_public_smoke.py | 269 | ferramenta | nome de ferramenta/fixture | 0 | 1 | 0 |
| engine/jobs/forex_shadow_queue.py | 589 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_demo_host.py, engine/storage/forex_shadow_json_export.py | 2 | 7 | 2 |
| engine/jobs/hunter_shadow_rehearsal.py | 1262 | ferramenta | entrada propria | 0 | 1 | 2 |
| engine/jobs/local_ecosystem_cycle.py | 98 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 2 | 3 |
| engine/jobs/macro_runtime.py | 47 | ativo via script | importado por scripts/run_macro_runtime.py | 1 | 2 | 0 |
| engine/jobs/metric_context_cycle.py | 143 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/local_ecosystem_cycle.py | 1 | 5 | 2 |
| engine/jobs/paper_calibration_cycle.py | 239 | ativo via script | importado por scripts/run_paper_cycle.py | 1 | 4 | 0 |
| engine/jobs/retencao.py | 83 | ferramenta | entrada propria | 0 | 1 | 1 |
| engine/jobs/rss_continuous.py | 327 | ferramenta | entrada propria | 0 | 1 | 3 |
| engine/jobs/rss_recovery.py | 393 | faltando ligacao | so outros sem-import importam: engine/jobs/rss_continuous.py | 1 | 6 | 4 |
| engine/launcher/__main__.py | 169 | incompleto | so outros sem-import importam: engine/coletor.py | 1 | 3 | 3 |
| engine/launcher/controller.py | 317 | faltando ligacao | so outros sem-import importam: engine/launcher/__main__.py | 1 | 2 | 1 |
| engine/launcher/win_api.py | 75 | faltando ligacao | so outros sem-import importam: engine/launcher/__main__.py, engine/launcher/controller.py | 3 | 3 | 1 |
| engine/launcher/win_tray.py | 144 | faltando ligacao | so outros sem-import importam: engine/launcher/__main__.py | 1 | 1 | 1 |
| engine/ops/backup.py | 372 | ativo via script | importado por scripts/backup_restaura_ultimo.py, scripts/backup_teste_restauracao.py | 8 | 13 | 6 |
| engine/ops/backup_drive.py | 124 | faltando ligacao | so outros sem-import importam: engine/ops/backup.py | 1 | 3 | 1 |
| engine/ops/backup_durable.py | 397 | ativo via script | importado por scripts/run_backup_daily.py | 5 | 5 | 0 |
| engine/ops/backup_espaco.py | 85 | ativo via script | importado por scripts/run_backup_daily.py | 1 | 2 | 1 |
| engine/ops/backup_fontes.py | 203 | ativo via script | importado por scripts/run_backup.py | 1 | 4 | 1 |
| engine/ops/backup_retention.py | 223 | ativo via script | importado por scripts/run_backup_daily.py | 3 | 6 | 1 |
| engine/ops/backup_rotacao.py | 126 | ativo via script | importado por scripts/run_backup_daily.py | 2 | 2 | 0 |
| engine/ops/backup_rotacao_24h7d.py | 52 | ativo via script | importado por scripts/run_backup_daily.py | 1 | 1 | 1 |
| engine/ops/backup_schedule.py | 281 | ativo via script | importado por scripts/run_backup_daily.py | 1 | 5 | 2 |
| engine/ops/backup_status.py | 95 | ativo via script | importado por scripts/run_backup_daily.py | 2 | 3 | 0 |
| engine/ops/buy_sentinel.py | 126 | incompleto | so outros sem-import importam: engine/jobs/hunter_shadow_rehearsal.py | 1 | 1 | 1 |
| engine/ops/coleta_publica_deriv.py | 708 | ativo via script | importado por scripts/coletor_launch.py | 2 | 6 | 9 |
| engine/ops/coleta_publica_escada.py | 333 | faltando ligacao | so outros sem-import importam: engine/ops/coleta_publica_deriv.py, engine/ops/coleta_universo.py | 2 | 1 | 2 |
| engine/ops/coleta_universo.py | 467 | ativo via script | importado por scripts/coletor_universo_launch.py | 1 | 4 | 3 |
| engine/ops/coletor_fontes.py | 91 | ativo via script | importado por scripts/run_coletor.py | 2 | 9 | 3 |
| engine/ops/first_use_flow.py | 128 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/ops/health_alert.py | 68 | faltando ligacao | so outros sem-import importam: engine/api/painel_estatico.py | 1 | 2 | 2 |
| engine/ops/http_fetchers.py | 208 | ativo via script | importado por scripts/run_coletor.py | 1 | 7 | 1 |
| engine/ops/setup_checks.py | 129 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/ops/setup_state.py | 129 | faltando ligacao | so outros sem-import importam: engine/api/primeiro_uso.py, engine/ops/first_use_flow.py | 3 | 5 | 1 |
| engine/ops/sql_allowlist.py | 132 | incompleto | so outros sem-import importam: engine/jobs/hunter_shadow_rehearsal.py | 1 | 2 | 1 |
| engine/ops/supervisor.py | 62 | faltando ligacao | so outros sem-import importam: engine/jobs/local_ecosystem_cycle.py | 1 | 1 | 4 |
| engine/ops/verified_demo_readonly.py | 156 | faltando ligacao | so testes importam | 0 | 2 | 2 |
| engine/relay/browser_fallback_guard.py | 121 | faltando ligacao | so testes importam | 0 | 2 | 3 |
| engine/relay/guarded_runner.py | 77 | faltando ligacao | so outros sem-import importam: engine/relay/public_capture.py | 1 | 2 | 2 |
| engine/relay/public_capture.py | 527 | ativo via script | importado por portable/launcher.py, portable/offline_check.py | 3 | 3 | 2 |
| engine/reporting.py | 663 | ativo via script | importado por scripts/report_8h.py | 3 | 7 | 0 |
| engine/risk/forex_strict_database.py | 107 | ativo via script | importado por scripts/aceite_2_harness.py | 1 | 1 | 0 |
| engine/signals/volume_profile.py | 155 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 2 | 3 |
| engine/signals/vwap.py | 177 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/signals/volume_profile.py | 1 | 4 | 2 |
| engine/stats/history.py | 84 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/storage/carimbo_flags.py | 31 | faltando ligacao | so testes importam | 0 | 2 | 1 |
| engine/storage/continuo_status.py | 384 | faltando ligacao | so outros sem-import importam: engine/api/continuo_readonly.py, engine/api/painel_estatico.py | 2 | 5 | 2 |
| engine/storage/criterio_desligar.py | 159 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/storage/flags_episodio.py | 175 | faltando ligacao | so outros sem-import importam: engine/storage/carimbo_flags.py | 1 | 3 | 3 |
| engine/storage/forex_demo_state.py | 63 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/api/forex_readonly.py, engine/api/main.py | 3 | 2 | 2 |
| engine/storage/forex_shadow_json_export.py | 33 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_context_demo.py | 1 | 3 | 2 |
| engine/storage/forex_status.py | 105 | faltando ligacao | so outros sem-import importam: engine/api/forex_readonly.py, engine/api/main.py | 3 | 4 | 1 |
| engine/storage/medidor_flags.py | 92 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/storage/raiox_operacao.py | 86 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/storage/relatorio_breakeven.py | 83 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/ui/homologacao.py | 241 | ferramenta | entrada propria | 0 | 1 | 1 |
| engine/ui/protocol.py | 359 | incompleto | so outros sem-import importam: engine/ui/ws_adapter.py, engine/ui/ws_server.py | 2 | 5 | 1 |
| engine/ui/ws_adapter.py | 39 | faltando ligacao | so testes importam | 0 | 1 | 1 |
| engine/ui/ws_server.py | 205 | faltando ligacao | so outros sem-import importam: engine/ui/homologacao.py, engine/ui/ws_adapter.py | 2 | 2 | 2 |

## Observacao: contra a lista conhecida

- docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt lista 170; o calculo acima achou 153.
- so na lista (hoje alcancaveis ou removidos): engine/application/candidatos_borda.py, engine/application/dispatch_multi_ciclo.py, engine/application/execucao_plano.py, engine/application/reserva_plano.py, engine/data/confidence_calibration.py, engine/data/fed_demo_window.py, engine/data/gdelt_doc.py, engine/data/latencia_medicao.py, engine/data/multi_par_politica.py, engine/data/plano_borda.py, engine/data/revisao_semanal.py, engine/ops/ciclo_preso.py, engine/ops/flags_update1.py, engine/relay/resource_guard.py, engine/risk/stake_cadeia.py, engine/storage/medidor_acerto.py, engine/storage/medidor_estatistica.py
- so no calculo: nenhum
- Contagens de conversas anteriores (290 modulos, 70 sem classe) nao sao forcadas: o numero de "sem classe" depende de quem classificou o que; aqui toda a lista sem import tem classe mecanica.

## Contagem por classe mecanica

- ativo via script: 33
- faltando ligacao: 87
- ferramenta: 18
- incompleto: 15

## Modulos alcancaveis (resumo)

198 modulos tem caminho de import a partir das raizes (lista completa: `scripts/checa_modulos.py`).

