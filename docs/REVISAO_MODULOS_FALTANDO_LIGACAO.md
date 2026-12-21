# Revisao dos modulos "faltando ligacao" e "incompletos" (28/11, Dev)

Decisao por modulo, a partir de docs/INVENTARIO_MODULOS.md (codigo) e docs/MAPA_MODULOS.md. As decisoes sao PROPOSTA/HIPOTESE do Dev; a decisao final e do dono. Nada foi ligado as cegas.

Totais: ATIVO fora das 3 raizes 8, COBERTO 3, FERRAMENTA de teste 5, FERRAMENTA (entrada manual) 2, LEGADO (marcado parado) 26, MANTER PREPARADO 40

Saida da lista: engine/jobs/rss_recovery.py (09/12, issue #269): ligado ao servico de news de producao (scripts/news_runtime_service.py chama rss_recovery.unlatch_http_cooldown entre rodadas); virou alcancavel da raiz e saiu do inventario.

Saida da lista: engine/api/config_local.py (validacao Windows DEMO): o ensaio segmentado reutiliza o validador da conta virtual antes de chamar o launcher instalado.

Saida da lista (etapa 3, rss/modulos parados): engine/data/rss_connector.py ligado como parser unico do NewsRuntime (fontes aprovadas gratuitas, sem chave); engine/storage/criterio_desligar.py, engine/storage/carimbo_flags.py, engine/storage/medidor_flags.py, engine/storage/raiox_operacao.py e engine/storage/relatorio_breakeven.py ligados como secoes somente-leitura da revisao semanal (engine/data/revisao_semanal.py:secoes_medicao, gravadas no journal pelo runner; nada aplicado, criterio so avisa), com engine/storage/flags_episodio.py alcancavel via carimbo_flags. Classificacao completa dos 171 em docs/CLASSIFICACAO_MODULOS_SEM_IMPORT.md; nenhum modulo apagado.

Saida da lista (issue 342): engine/agents/memory_consolidation.py ligado de fabrica no ciclo noturno (memory_runtime.run_nightly_cycle consolida o dia UTC anterior de todos os escopos do ledger; leitura pelo pacote de contexto; descritiva, sem gate por taxa de acerto).

Saida da lista (lote C): engine/agents/memory_capacity.py e engine/agents/memory_archive_index.py ligados de fabrica no ciclo noturno (memory_runtime.run_nightly_cycle arquiva o mes UTC anterior completo, constroi/verifica o indice sidecar e mede capacidade/telemetria; copia local, raw intacto, sem gate).

Nao arquivei nem apaguei nada. "LEGADO (proposta)" = candidato a arquivar se o dono concordar. "LIGAR" so entra como opt-in com teste depois que o dono escolher o consumidor.

Saida da lista (frente 3, entrypoints vivos): as raizes da trava ganharam engine/api/painel_readonly_main.py, engine/application/omni_app_bootstrap.py e scripts/run_backup_daily.py (lancados por ops/painel/*.ps1 e pelo instalador); 17 linhas desta revisao sairam porque os modulos ja eram alcancaveis por esses entrypoints, incl. engine/storage/forex_demo_state.py (era LEGADO, e vivo via painel).

Saida da lista (frente 3 lote 2): 37 linhas sairam -- 19 modulos de lixo de cluster fechado removidos por ordem do dono e 18 alcancaveis so por ferramenta com entrada propria registrada (RAIZES_FERRAMENTA). Restam 31 linhas, batendo com faltando-ligacao/incompleto do inventario (38 sem import: 31 aqui + 7 ferramenta mecanica).

| Modulo | Classe mecanica | Evidencia | Decisao proposta | Porque |
|---|---|---|---|---|
| engine/agents/evidence_context.py | faltando ligacao | so testes importam | MANTER PREPARADO | frente D (selecao de analise/memoria); sem consumidor; so liga com decisao do dono |
| engine/agents/forex_candle_shadow_settlement.py | faltando ligacao | so outros sem-import importam: engine/jobs/forex_demo_host.p | LEGADO (marcado parado) | pipeline forex NO_BUY observado; mesma responsabilidade que o runner continuo (coleta e voto); parado em docs/MODULOS_LEGADO.txt, sem apagar nem mover (decisão registrada) |
| engine/agents/forex_shadow_baselines.py | faltando ligacao | so outros sem-import importam: engine/agents/forex_candle_sh | LEGADO (marcado parado) | pipeline forex NO_BUY observado; mesma responsabilidade que o runner continuo (coleta e voto); parado em docs/MODULOS_LEGADO.txt, sem apagar nem mover (decisão registrada) |
| engine/agents/research_budget.py | faltando ligacao | so testes importam | MANTER PREPARADO | frente D (selecao de analise/memoria); sem consumidor; so liga com decisao do dono |
| engine/application/composer.py | faltando ligacao | so testes importam | MANTER PREPARADO | preparatorio de relay/composer; sem consumidor no runner atual |
| engine/application/session_binding.py | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py | MANTER PREPARADO | preparatorio de relay/composer; sem consumidor no runner atual |
| engine/application/sources_runner.py | faltando ligacao | so testes importam | MANTER PREPARADO | preparatorio de relay/composer; sem consumidor no runner atual |
| engine/backtest/paper_rise_fall.py | faltando ligacao | so testes importam | FERRAMENTA de teste | backtest offline |
| engine/bridge/agent_view.py | faltando ligacao | so outros sem-import importam: engine/bridge/panel_display_a | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/authenticated_ingress.py | faltando ligacao | so testes importam | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/deadline_transport.py | faltando ligacao | so testes importam | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/https_transport.py | incompleto | so outros sem-import importam: engine/bridge/authenticated_i | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/nonce_store.py | faltando ligacao | so outros sem-import importam: engine/bridge/authenticated_i | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/panel_display_age.py | faltando ligacao | so outros sem-import importam: engine/bridge/panel_receiver_ | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/panel_snapshot.py | faltando ligacao | so outros sem-import importam: engine/bridge/panel_display_a | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/relay_ref.py | faltando ligacao | so testes importam | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/snapshot_producer.py | faltando ligacao | so outros sem-import importam: engine/bridge/panel_snapshot. | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/bridge/telemetry.py | incompleto | so outros sem-import importam: engine/bridge/panel_snapshot. | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |
| engine/application/aplicador_contrato.py | faltando ligacao | so testes importam | MANTER PREPARADO | ligacao 3B: aplicador por contrato pronto (mesmo caminho atomico); liga no runner (dispatch multi-candidato) apos dry+soak |
| engine/execution/buy_port.py | incompleto | so testes importam | MANTER PREPARADO | caminho de compra: so por decisao do dono, nunca ligo |
| engine/execution/intent_guard.py | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py, | MANTER PREPARADO | caminho de compra: so por decisao do dono, nunca ligo |
| engine/execution/open_prepare.py | faltando ligacao | so outros sem-import importam: engine/execution/buy_port.py | MANTER PREPARADO | caminho de compra: so por decisao do dono, nunca ligo |
| engine/execution/order_reconcile.py | incompleto | so testes importam | MANTER PREPARADO | caminho de compra: so por decisao do dono, nunca ligo |
| engine/execution/startup_read.py | faltando ligacao | so testes importam | MANTER PREPARADO | caminho de compra: so por decisao do dono, nunca ligo |
| engine/jobs/forex_demo_host.py | faltando ligacao | so outros sem-import importam: engine/jobs/forex_context_dem | LEGADO (marcado parado) | pipeline forex NO_BUY observado; mesma responsabilidade que o runner continuo (coleta e voto); parado em docs/MODULOS_LEGADO.txt, sem apagar nem mover (decisão registrada) |
| engine/jobs/forex_shadow_queue.py | faltando ligacao | so outros sem-import importam: engine/jobs/forex_demo_host.p | LEGADO (marcado parado) | pipeline forex NO_BUY observado; mesma responsabilidade que o runner continuo (coleta e voto); parado em docs/MODULOS_LEGADO.txt, sem apagar nem mover (decisão registrada) |
| engine/ops/supervisor.py | faltando ligacao | so outros sem-import importam: engine/jobs/local_ecosystem_c | MANTER PREPARADO | ops de primeiro uso/supervisao/coletor; dono/Driver decide |
| engine/ops/verified_demo_readonly.py | faltando ligacao | so testes importam | FERRAMENTA de teste | ensaio cacador / verificacao DEMO read-only |
| engine/relay/browser_fallback_guard.py | faltando ligacao | so testes importam | MANTER PREPARADO | preparatorio de relay/composer; sem consumidor no runner atual |
| engine/storage/forex_shadow_json_export.py | faltando ligacao | so outros sem-import importam: engine/jobs/forex_context_dem | LEGADO (marcado parado) | pipeline forex NO_BUY observado; mesma responsabilidade que o runner continuo (coleta e voto); parado em docs/MODULOS_LEGADO.txt, sem apagar nem mover (decisão registrada) |
| engine/ui/ws_adapter.py | faltando ligacao | so testes importam | MANTER PREPARADO | frente nuvem/UI/Windows; ligar e decisao do dono e teste so no Windows pelo Driver |

Ligacao feita (sai da lista): engine/ops/flags_update1.py - LIGADO na etapa 1 da cirurgia 3B (30/11): o runner (scripts/aceite_1_live_demo.py) le ODT_MULTI_PAR via ligada(); default do build ON, '0' = rollback serial.
Ligacao feita (saem da lista): engine/application/dispatch_multi_ciclo.py + engine/application/candidatos_borda.py - LIGADOS na etapa 3b-runner da cirurgia 3B (30/11): o runner orquestra a borda multi via executar_borda_async (gate PAUSAR+limite diario re-lido por contrato) e monta candidatos com montar_candidatos.
Ligacao feita (saem da lista): a cadeia 3B inteira (engine/application/execucao_plano.py, engine/application/reserva_plano.py, engine/data/plano_borda.py, engine/data/multi_par_politica.py, engine/data/stake_cadeia.py -> engine/risk/stake_cadeia.py, engine/data/confidence_calibration.py) ficou LIGADA transitivamente na etapa 3b-runner (30/11): o runner importa dispatch_multi_ciclo + candidatos_borda, que puxam o restante.
