# Inventario de modulos engine (gerado do codigo)

Gerado por `python scripts/inventario_modulos.py --out docs/INVENTARIO_MODULOS.md`; reproduzivel, so leitura (AST). Raizes de alcance (runtime vivo): scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py, scripts/news_runtime_service.py, engine/api/painel_readonly_main.py, engine/application/omni_app_bootstrap.py, scripts/run_backup_daily.py. Ferramentas com entrada propria (fora do runtime, registradas em RAIZES_FERRAMENTA de scripts/checa_modulos.py): scripts/aceite_2_harness.py, scripts/aceite_3_harness.py, scripts/aceite_5_monitor.py, scripts/capture_deriv_public.py, scripts/coletor_launch.py, scripts/coletor_universo_launch.py, scripts/ecosystem_health.py, scripts/forex_offline_rehearsal.py, scripts/forex_public_catalog_once.py, scripts/normalize_history_csv.py, scripts/normalize_rate_calendar.py, scripts/run_backup.py, scripts/run_coletor.py, scripts/run_macro_runtime.py, scripts/run_paper_cycle.py, scripts/validate_capture.py, engine/api/private_server.py, engine/backtest/team_comparison.py, engine/bridge/pairing.py, engine/coletor.py, engine/data/backfill.py, engine/data/tick_recorder.py, engine/jobs/backup.py, engine/jobs/hunter_shadow_rehearsal.py, engine/jobs/retencao.py, engine/jobs/rss_continuous.py, engine/launcher/__main__.py, engine/ops/coleta_publica_deriv.py, engine/ops/coleta_universo.py, engine/ui/homologacao.py.

Classe abaixo e MECANICA (heuristica, HIPOTESE). As classes A..E do docs/MAPA_MODULOS.md sao decisao do dono; esta tabela e a evidencia.

- modulos engine: 342; alcancaveis das raizes vivas: 255; alcancaveis so por ferramenta: 48; sem import alcancavel: 39.

## Modulos sem import alcancavel

| Modulo | Linhas | Classe mecanica | Evidencia | Importam (prod) | Importam (testes) | Citado em ops/doc |
|---|---|---|---|---|---|---|
| engine/agents/evidence_context.py | 32 | faltando ligacao | so testes importam | 0 | 2 | 3 |
| engine/agents/forex_candle_shadow_settlement.py | 112 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_demo_host.py, engine/jobs/forex_shadow_queue.py | 2 | 1 | 3 |
| engine/agents/forex_shadow_baselines.py | 112 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/agents/forex_candle_shadow_settlement.py, engine/jobs/forex_demo_host.py | 3 | 3 | 3 |
| engine/agents/memory_replay.py | 68 | ferramenta | citado em ops/doc | 0 | 1 | 3 |
| engine/agents/research_budget.py | 391 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/application/analise_continua.py | 224 | faltando ligacao | so testes importam | 0 | 1 | 0 |
| engine/application/aplicador_contrato.py | 88 | faltando ligacao | so testes importam | 0 | 3 | 2 |
| engine/application/composer.py | 175 | faltando ligacao | so testes importam | 0 | 7 | 4 |
| engine/application/session_binding.py | 76 | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py | 1 | 2 | 3 |
| engine/application/sources_runner.py | 125 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/backtest/collector_sqlite_harness.py | 50 | ferramenta | citado em ops/doc | 0 | 1 | 5 |
| engine/backtest/paper_rise_fall.py | 116 | faltando ligacao | so testes importam | 0 | 2 | 4 |
| engine/bridge/agent_view.py | 114 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_display_age.py, engine/bridge/panel_snapshot.py | 2 | 4 | 2 |
| engine/bridge/authenticated_ingress.py | 123 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/bridge/deadline_transport.py | 224 | faltando ligacao | so testes importam | 0 | 1 | 3 |
| engine/bridge/https_transport.py | 452 | incompleto | so outros sem-import importam: engine/bridge/authenticated_ingress.py, engine/bridge/deadline_transport.py | 2 | 3 | 2 |
| engine/bridge/nonce_store.py | 145 | faltando ligacao | so outros sem-import importam: engine/bridge/authenticated_ingress.py | 1 | 2 | 3 |
| engine/bridge/panel_display_age.py | 238 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_receiver_fixture.py | 1 | 2 | 2 |
| engine/bridge/panel_receiver_fixture.py | 237 | ferramenta | citado em ops/doc | 0 | 1 | 2 |
| engine/bridge/panel_snapshot.py | 80 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_display_age.py, engine/bridge/panel_receiver_fixture.py | 2 | 3 | 2 |
| engine/bridge/relay_ref.py | 97 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/bridge/snapshot_producer.py | 264 | faltando ligacao | so outros sem-import importam: engine/bridge/panel_snapshot.py | 1 | 2 | 2 |
| engine/bridge/telemetry.py | 646 | incompleto | so outros sem-import importam: engine/bridge/panel_snapshot.py, engine/bridge/relay_ref.py | 3 | 5 | 4 |
| engine/data/rss_fixtures.py | 382 | ferramenta | citado em ops/doc | 0 | 3 | 1 |
| engine/data/w3_selection_audit.py | 67 | ferramenta | citado em ops/doc | 0 | 3 | 2 |
| engine/execution/buy_port.py | 768 | incompleto | so testes importam | 0 | 7 | 4 |
| engine/execution/intent_guard.py | 225 | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py, engine/execution/open_prepare.py | 3 | 3 | 2 |
| engine/execution/open_prepare.py | 109 | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py | 1 | 1 | 2 |
| engine/execution/order_reconcile.py | 281 | incompleto | so testes importam | 0 | 2 | 2 |
| engine/execution/startup_read.py | 342 | faltando ligacao | so testes importam | 0 | 1 | 2 |
| engine/jobs/fixture_execution_report.py | 32 | ferramenta | citado em ops/doc | 0 | 1 | 1 |
| engine/jobs/forex_demo_host.py | 663 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_public_smoke.py | 1 | 8 | 5 |
| engine/jobs/forex_public_smoke.py | 269 | ferramenta | citado em ops/doc | 0 | 1 | 1 |
| engine/jobs/forex_shadow_queue.py | 607 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so outros sem-import importam: engine/jobs/forex_demo_host.py, engine/storage/forex_shadow_json_export.py | 2 | 8 | 3 |
| engine/ops/supervisor.py | 62 | faltando ligacao | so testes importam | 0 | 1 | 5 |
| engine/ops/verified_demo_readonly.py | 156 | faltando ligacao | so testes importam | 0 | 2 | 3 |
| engine/relay/browser_fallback_guard.py | 121 | faltando ligacao | so testes importam | 0 | 2 | 5 |
| engine/storage/forex_shadow_json_export.py | 33 | faltando ligacao | LEGADO (parado, docs/MODULOS_LEGADO.txt); so testes importam | 0 | 3 | 3 |
| engine/ui/ws_adapter.py | 39 | faltando ligacao | so testes importam | 0 | 1 | 2 |

## Observacao: contra a lista conhecida

- docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt lista 38; o calculo acima achou 39.
- so na lista (hoje alcancaveis ou removidos): nenhum
- so no calculo: engine/application/analise_continua.py
- Contagens de conversas anteriores (290 modulos, 70 sem classe) nao sao forcadas: o numero de "sem classe" depende de quem classificou o que; aqui toda a lista sem import tem classe mecanica.

## Contagem por classe mecanica

- faltando ligacao: 28
- ferramenta: 7
- incompleto: 4

## Modulos alcancaveis (resumo)

255 modulos tem caminho de import a partir das raizes vivas e 48 so a partir de ferramenta com entrada propria (lista completa: `scripts/checa_modulos.py`).

