# Flags ODT_* (gerado do codigo)

Gerado por `python scripts/inventario_flags.py --out docs/FLAGS_OPT_IN.md`; reproduzivel, so leitura. "No perfil" = valor em `_PERFIL_ENV_FIXA` do launcher (ligada no DEMO continuo); "-" = fora do perfil (default do codigo). Nota = efeito e rollback, de docs/FLAGS_OPT_IN_NOTAS.txt (so as flags com decisao registrada).

- flags lidas no codigo: 155; no perfil: 41; com nota: 23.

| Flag | No perfil | Lida em | Testes | Efeito | Rollback |
|---|---|---|---|---|---|
| ODT_ACEITE_DEMO_LOGINID | - | scripts/aceite_2_harness.py, scripts/aceite_3_harness.py | 0 | (sem nota) | (sem nota) |
| ODT_ANALISE_CONTINUA | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | (sem nota) | (sem nota) |
| ODT_ANALISE_CONTINUA_MODELO | - | scripts/aceite_1_live_demo.py | 0 | (sem nota) | (sem nota) |
| ODT_ANALISE_CONTINUA_TOKENS_EST | - | scripts/aceite_1_live_demo.py | 0 | (sem nota) | (sem nota) |
| ODT_ANTI_OVERFIT | - | engine/application/forex_demo_relay.py, engine/data/saude_fontes.py +1 | 5 | (sem nota) | (sem nota) |
| ODT_APRENDIZADO_LLM | `1` | engine/application/forex_demo_relay.py, scripts/aceite_1_live_demo.py +1 | 14 | (sem nota) | (sem nota) |
| ODT_APRENDIZADO_NUMERICO | `1` | engine/application/forex_demo_relay.py, engine/data/saude_fontes.py +2 | 15 | (sem nota) | (sem nota) |
| ODT_ATLAS_CALIBRA | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 3 | (sem nota) | (sem nota) |
| ODT_ATLAS_MOEDAS | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 2 | (sem nota) | (sem nota) |
| ODT_ATLAS_USD_FEED | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 3 | (sem nota) | (sem nota) |
| ODT_BACKUP_LOGS | `1` | engine/data/saude_fontes.py, engine/ops/backup_fontes.py +1 | 4 | (sem nota) | (sem nota) |
| ODT_BACKUP_MARGEM_LIVRE_MB | - | engine/ops/backup_espaco.py | 0 | (sem nota) | (sem nota) |
| ODT_BACKUP_TETO_MB | - | engine/ops/backup_espaco.py | 0 | (sem nota) | (sem nota) |
| ODT_BORDA_ENCERRA_E8 | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | (sem nota) | (sem nota) |
| ODT_CANDLE_REVISAO_SEM_STOP | - | engine/data/forex_public_feed.py, scripts/gerar_evidencia_dry_instalado.py +1 | 1 | (sem nota) | (sem nota) |
| ODT_CANDLE_REVISAO_SUSPEITA_PIPS | - | engine/data/forex_public_feed.py | 0 | (sem nota) | (sem nota) |
| ODT_CANDLE_REVISAO_TOL_PIPS | - | engine/data/forex_public_feed.py | 0 | (sem nota) | (sem nota) |
| ODT_CANDLE_TICKS | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 2 | (sem nota) | (sem nota) |
| ODT_CFG_ | - | scripts/dry_env_efetivo.py, scripts/launcher_demo_continuo.py | 3 | (sem nota) | (sem nota) |
| ODT_CFG_LLM_SERVICE | - | engine/application/omni_app_bootstrap.py, scripts/checa_credenciais_dry.py +3 | 10 | (sem nota) | (sem nota) |
| ODT_CFG_LLM_USERNAME | - | engine/application/omni_app_bootstrap.py, scripts/checa_credenciais_dry.py +2 | 10 | (sem nota) | (sem nota) |
| ODT_CFG_PIN | - | scripts/dry_env_efetivo.py, scripts/gerar_evidencia_dry_instalado.py | 11 | (sem nota) | (sem nota) |
| ODT_CFG_RELAY | - | engine/api/config_local.py, engine/application/forex_demo_relay.py +3 | 3 | (sem nota) | (sem nota) |
| ODT_CFG_SERVICE | - | scripts/checa_credenciais_dry.py, scripts/dry_env_efetivo.py +1 | 6 | (sem nota) | (sem nota) |
| ODT_CFG_USERNAME | - | scripts/checa_credenciais_dry.py, scripts/dry_env_efetivo.py +1 | 4 | (sem nota) | (sem nota) |
| ODT_CICLO_NOTURNO | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py +1 | 2 | Ciclo noturno completo (issue 342): launcher agenda reflexao, treino, prova walk-forward e troca so se melhor entre episodios; runner compoe pesos da versao ativa e aplica piso 0,90 em todas as rotas. Ligada de fabrica no perfil | ODT_CICLO_NOTURNO=0 no processo do launcher desliga a agenda; tirar do perfil desliga o consumo no runner |
| ODT_CICLO_PRESO | `1` | engine/ops/ciclo_preso.py, scripts/aceite_1_live_demo.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_CICLO_PRESO_LIMITE_S | - | engine/ops/ciclo_preso.py | 1 | (sem nota) | (sem nota) |
| ODT_CI_DEMO_TOKEN | - | scripts/evidencia_harness/segmento_demo_windows.py | 1 | (sem nota) | (sem nota) |
| ODT_COBERTURA_JANELA | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 2 | (sem nota) | (sem nota) |
| ODT_COLETA_ROOT | - | engine/ops/coleta_publica_deriv.py, engine/ops/coleta_universo.py | 0 | (sem nota) | (sem nota) |
| ODT_COLETA_UNIVERSO | - | engine/ops/coleta_universo.py, scripts/coletor_universo_launch.py | 1 | (sem nota) | (sem nota) |
| ODT_COLETA_UNIVERSO_PARES | - | engine/ops/coleta_universo.py | 0 | (sem nota) | (sem nota) |
| ODT_CORTE_DISPATCH_EPOCH | - | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 2 | (sem nota) | (sem nota) |
| ODT_COT | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_CRUZA_DB_PRODUCAO | - | scripts/cruza_divergencia_producao.py | 1 | (sem nota) | (sem nota) |
| ODT_CRUZA_PIN | - | scripts/cruza_divergencia_producao.py | 1 | (sem nota) | (sem nota) |
| ODT_CRUZA_PORTFOLIO_JSON | - | scripts/cruza_divergencia_producao.py | 1 | (sem nota) | (sem nota) |
| ODT_CRUZA_SERVICE | - | scripts/cruza_divergencia_producao.py | 1 | (sem nota) | (sem nota) |
| ODT_CRUZA_USERNAME | - | scripts/cruza_divergencia_producao.py | 1 | (sem nota) | (sem nota) |
| ODT_DEBATE_GROQ_PRIMEIRO | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 3 | (sem nota) | (sem nota) |
| ODT_DEMO_ACCOUNT_ID | - | engine/api/config_local.py, engine/application/omni_app_bootstrap.py | 1 | (sem nota) | (sem nota) |
| ODT_DEMO_SIDE_RECEIPT | - | scripts/aceite_1_live_demo.py | 1 | OFF por padrao; com 1 so observa recibos novos e POC terminal de Forex DEMO, sem influir no voto, compra ou liquidacao | Remover do ambiente; sem retroagir nem apagar a prova ja gravada |
| ODT_DOLAR_AMPLO_MEDICAO | - | engine/data/dolar_contexto_medicao.py | 1 | Medicao pura da forca do dolar (item 18: USD do provider existente + dolar amplo do Fed, serie FRED DTWEXBGS diaria via cache - NAO e o DXY, rotulo dolar_amplo_fed; com fonte e idade_s; so journal/audit/exibicao, zero influencia no voto): ligada por padrao, so registra, nunca bloqueia. EXCECAO ao framework de flags (ordem registrada 03/12): medicao pura NAO recusa episodio - valor invalido cai no default ligado com erro logado claro | Remover a flag |
| ODT_DRY_FORCA_PARES | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_DXY_SEMENTE | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | (sem nota) | (sem nota) |
| ODT_EPISODIO_MAX_MINUTOS | - | scripts/launcher_demo_continuo.py | 1 | (sem nota) | (sem nota) |
| ODT_ERROS_LOG | `1` | engine/agents/llm.py, engine/ops/erros_log.py +1 | 7 | (sem nota) | (sem nota) |
| ODT_ESFORCO_AGENTE | - | scripts/aceite_1_live_demo.py | 3 | Esforco de raciocinio por agente (fora do perfil) | Remover a flag |
| ODT_FALLBACK_ANTECIPADO_E20 | - | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | Issue #268 (decisao registrada 09/12): cancelamento antecipado E-20 da pipeline para a reserva do FALLBACK_FORCADO com candidato pronto (perfil DEMO com tolerancia; teto E-12/E-8 segue como rede; rotulo timer_e20 no log) | Remover a flag; o runner volta ao cancelamento legado (teto E-12/E-8), sem nada a desfazer |
| ODT_FASES_LOG | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | (sem nota) | (sem nota) |
| ODT_FEED_WARMUP | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 5 | (sem nota) | (sem nota) |
| ODT_FILA_BORDA_RESUMIDA | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | (sem nota) | (sem nota) |
| ODT_FLAG | - | engine/storage/flags_episodio.py, engine/storage/migracoes.py | 1 | (sem nota) | (sem nota) |
| ODT_FLAG_ | - | engine/storage/flags_episodio.py, engine/storage/streak_stake.py | 2 | (sem nota) | (sem nota) |
| ODT_FLAG_ENABLE_ATLAS_ADJUSTMENT | - | engine/storage/flags_episodio.py | 1 | (sem nota) | (sem nota) |
| ODT_FLAG_ENABLE_PROFIT_FLOOR | - | engine/storage/flags_episodio.py | 2 | (sem nota) | (sem nota) |
| ODT_FLAG_ENABLE_QUORUM_CHECK | - | engine/storage/flags_episodio.py | 2 | (sem nota) | (sem nota) |
| ODT_FLAG_ENABLE_RISK_MANAGEMENT | - | engine/storage/flags_episodio.py | 1 | (sem nota) | (sem nota) |
| ODT_FLAG_ENABLE_TOKEI_GATE | - | engine/storage/flags_episodio.py | 3 | (sem nota) | (sem nota) |
| ODT_FLAG_EXPOSICAO_MOEDA | `1` | engine/storage/exposicao_moeda.py, engine/storage/flags_episodio.py +1 | 7 | Bloqueio total por exposicao de moeda com direcao (item 16, ordem registrada 03/12): CALL=+base/-cotada, PUT inverte; mesmo sinal em moeda ja exposta = recusa total (gate_reason exposicao_moeda); fonte unica FOREX_UNIVERSE_20261112; leitura das abertas = leitura do reconnect, falha = recusa fail-closed; DEMO e REAL nunca se somam. EXCECAO ao framework (ordem registrada 03/12): nasce DESLIGADA; valor invalido RECUSA o episodio | Remover a flag |
| ODT_FLAG_ITEM21_TOGGLE_DIAG | - | engine/storage/ajustes_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_FLAG_ITEM6_PISO_ENV | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_FLAG_STREAK_STAKE | `1` | engine/storage/flags_episodio.py, engine/storage/streak_stake.py +2 | 3 | Redutor de stake por streak de perdas (item 15, ordem registrada 03/12): apos 3 perdas consecutivas em ops DEMO liquidadas, metade do stake ate a ULTIMA das duas janelas (1h E 5 edges desde a ativacao); NUNCA aumenta (sem martingale); piso US$0,35 com stake_piso_minimo no journal de->para; vitoria quebra o streak. DEMO only: no REAL quem valida e o guard. EXCECAO ao framework de flags (aprovada 05:52:36, registrada 03/12): nasce DESLIGADA (FLAGS_DEFAULT_DESLIGADA); valor invalido RECUSA o episodio (regra do framework mantida). Erro de leitura das ops = stake base inalterado (fail-closed) | Remover a flag |
| ODT_FOREX_LIMITE_PERDA_DIARIA_USD | - | engine/risk/forex_stake_cfg.py, scripts/dry_3b.py | 9 | Limite manual de perda diaria; vazio = "limite de perda: DESLIGADO"; menor que 1 entrada = aviso; invalido = recusa | Deixar vazio |
| ODT_FOREX_LIMITE_PERDA_SESSAO_USD | - | engine/risk/forex_stake_cfg.py, scripts/dry_3b.py | 6 | Limite manual de perda da sessao; vazio = "limite de perda: DESLIGADO"; menor que 1 entrada = aviso; invalido = recusa | Deixar vazio |
| ODT_FOREX_NEWS_DB | - | engine/application/omni_app_bootstrap.py, engine/ops/news_boot_diag.py +3 | 15 | (sem nota) | (sem nota) |
| ODT_FOREX_NEWS_STATUS | - | engine/application/omni_app_bootstrap.py, engine/ops/news_boot_diag.py +3 | 7 | (sem nota) | (sem nota) |
| ODT_FOREX_STAKE_USD | - | engine/risk/forex_stake_cfg.py | 14 | Valor por entrada no forex: decimal ate 2 casas, minimo da Deriv, sem teto, congelado na sessao; invalido = recusa da sessao | Tirar do ambiente (volta 1 USD) |
| ODT_FXNEWSBIAS_ENABLED | - | engine/data/saude_fontes.py | 0 | (sem nota) | (sem nota) |
| ODT_FXNEWSBIAS_FETCH | - | scripts/launcher_demo_continuo.py, scripts/news_runtime_service.py | 3 | (sem nota) | (sem nota) |
| ODT_FXNEWSBIAS_JSON | - | engine/ops/news_boot_diag.py, scripts/aceite_1_live_demo.py +2 | 3 | (sem nota) | (sem nota) |
| ODT_GATE_SOMBRA | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 2 | (sem nota) | (sem nota) |
| ODT_GDELT_DOC_DB | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +2 | 3 | (sem nota) | (sem nota) |
| ODT_GDELT_DOC_FETCH | - | scripts/launcher_demo_continuo.py, scripts/news_runtime_service.py | 3 | (sem nota) | (sem nota) |
| ODT_GDELT_EVENTS_DB | - | scripts/news_runtime_service.py | 0 | (sem nota) | (sem nota) |
| ODT_GDELT_EVENTS_FETCH | - | scripts/launcher_demo_continuo.py, scripts/news_runtime_service.py | 1 | (sem nota) | (sem nota) |
| ODT_GOLDEN_REPLAY | - | scripts/aceite_1_live_demo.py | 5 | No-op total da revisao semanal (item C) em replay com relogio injetado (golden 3B e fixtures); NUNCA setar no vivo - so fixtures de replay pinam (ordem 03/12: replay se detecta por flag, nao por relogio, pro relatorio de domingo nao sumir calado se o ciclo vivo atrasar) | Remover a flag do ambiente da fixture |
| ODT_GRAFICO | `1` | engine/agents/team.py, engine/storage/forex_agent_settlement_json.py +2 | 8 | (sem nota) | (sem nota) |
| ODT_HEALTH_HOST | - | engine/orchestrator.py | 1 | (sem nota) | (sem nota) |
| ODT_HOME | - | engine/bridge/odt_logger.py, engine/coletor.py +1 | 7 | (sem nota) | (sem nota) |
| ODT_ITEM11_PAYOUT_SINAL | - | engine/storage/payout_sinal_medicao.py | 0 | Medicao pura do payout do sinal (cotado do contrato vs usado na decisao, item 11): ligada por padrao, so registra, nunca bloqueia. EXCECAO ao framework de flags (ordem registrada 03/12): medicao pura NAO recusa episodio - valor invalido cai no default ligado com erro logado claro | Remover a flag |
| ODT_ITEM6_PAYOUT_CONF | - | engine/data/payout_peso.py | 3 | (sem nota) | (sem nota) |
| ODT_LLM_MODEL_ARG | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_LLM_TOP_N | - | scripts/simula_cota_dia.py | 0 | (sem nota) | (sem nota) |
| ODT_LLM_TOP_N_REAL | - | scripts/aceite_1_live_demo.py | 3 | Limite de candidatos com LLM no REAL (fora do perfil) | Remover a flag |
| ODT_LLM_TOP_N_SOMBRA | - | scripts/aceite_1_live_demo.py, scripts/conta_top_n.py | 1 | (sem nota) | (sem nota) |
| ODT_LOG_CONTAGEM_PROVEDOR | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | Log de contagem por provedor (ligado no perfil) | Tirar do perfil |
| ODT_MACRO_OFICIAL_FETCH | `1` | engine/data/macro_oficial_fetch.py, scripts/launcher_demo_continuo.py +1 | 3 | (sem nota) | (sem nota) |
| ODT_MEDIDOR_RESERVA | `1` | engine/agents/medidor_cota.py, scripts/aceite_1_live_demo.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_MEDIDOR_SKIP_SEM_HTTP | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_MEMORIA_CONSOLIDADA | `1` | engine/data/agent_learning.py, scripts/aceite_1_live_demo.py +1 | 3 | Resumo diario por agente e por par em agents-memory/consolidado, injetado em results.consolidado_diario da memoria dos agentes | LIGADA no perfil DEMO no 1o update (ordem 30/11 13:51); consolidado/ derivado, nunca apaga registros |
| ODT_MOTIVO_VOTO | `1` | engine/storage/forex_agent_settlement_json.py, scripts/aceite_1_live_demo.py +1 | 3 | Motivo detalhado por voto indisponivel (ligado no perfil) | Tirar do perfil |
| ODT_MULTIRROUND_CADEIA | - | engine/agents/llm.py | 1 | (sem nota) | (sem nota) |
| ODT_MULTIRROUND_TIMEOUT_ROTA_S | - | engine/agents/llm.py, scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_MULTI_PAR | - | engine/application/dispatch_multi_ciclo.py, engine/ops/flags_update1.py +1 | 29 | (sem nota) | (sem nota) |
| ODT_NETWORK_WATCHDOG_JSON | - | engine/api/painel_estatico.py, engine/api/painel_readonly.py | 1 | (sem nota) | (sem nota) |
| ODT_NEWS_BOOT_DIAG | `1` | engine/ops/news_boot_diag.py, scripts/aceite_1_live_demo.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_NEWS_CADEIA | - | engine/agents/base.py, scripts/aceite_1_live_demo.py +2 | 3 | (sem nota) | (sem nota) |
| ODT_NEWS_FF_CACHE_PATH | - | engine/jobs/news_runtime.py, scripts/news_runtime_service.py | 2 | (sem nota) | (sem nota) |
| ODT_NEWS_TIMEOUT_CADEIA_S | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_NEWS_TIMEOUT_ROTA_S | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_PARCIAL_PRIMEIRA_MERCADO_ABERTO | - | engine/data/forex_public_feed.py, scripts/gerar_evidencia_dry_instalado.py +1 | 1 | (sem nota) | (sem nota) |
| ODT_PARSE_ABSTENCAO | `1` | engine/agents/base.py, scripts/launcher_demo_continuo.py | 2 | (sem nota) | (sem nota) |
| ODT_PAR_HORA_SOMBRA | - | engine/ops/flags_update1.py | 1 | (sem nota) | (sem nota) |
| ODT_PAR_TROCA_EXCLUI_OCUPADOS | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 1 | (sem nota) | (sem nota) |
| ODT_PAYOUT_DIRECAO | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 1 | (sem nota) | (sem nota) |
| ODT_PII_COMPRIMENTOS_EXTRA | - | scripts/pii_slug_guarda.py | 1 | (sem nota) | (sem nota) |
| ODT_PII_HASHES_EXTRA | - | scripts/pii_slug_guarda.py | 1 | (sem nota) | (sem nota) |
| ODT_POLICY_CADEIA | - | engine/agents/llm.py, scripts/aceite_1_live_demo.py +1 | 4 | (sem nota) | (sem nota) |
| ODT_POOL_COMPUTE_ | - | scripts/aceite_1_live_demo.py | 0 | (sem nota) | (sem nota) |
| ODT_POOL_COMPUTE_WORKERS | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_PRE_TREINO | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_QUORUM_5DE8 | - | scripts/contrafactual_quorum.py, scripts/launcher_demo_continuo.py | 6 | (sem nota) | (sem nota) |
| ODT_RAM_AVISO_PCT | - | scripts/aceite_5_monitor.py | 2 | (sem nota) | (sem nota) |
| ODT_RECONCILIA_NO_BOOT | `1` | scripts/launcher_demo_continuo.py | 4 | Restart com contrato aberto reconcilia da Deriv no boot (1 spawn --reconcile-only read-only) em vez de HALT intents_manual_review; fail-closed: nao reconciliavel, falha ou audit sujo = halt manual (DONO, ligado no instalador) | Remover a flag do perfil do launcher; volta o HALT manual no boot com pendencia |
| ODT_RECONCILIA_UNKNOWN | - | engine/application/forex_demo_dispatch_ledger.py, engine/data/deriv_demo_reconciliation.py +1 | 7 | Startup do runner: so se houver intent unknown sem contrato, le portfolio e profit_table (somente leitura, DEMO) e resolve para resolved_no_buy so com prova da corretora; senao segue unknown. 1 retentativa unica aos 900 s | Remover a flag do ambiente; nada a desfazer (a evidencia gravada fica em unknown_resolution_evidence) |
| ODT_RELAY_ENABLED | `1` | engine/application/forex_demo_relay.py, engine/data/saude_fontes.py +3 | 10 | (sem nota) | (sem nota) |
| ODT_RELAY_HMAC_SECRET | - | engine/application/forex_demo_relay.py, scripts/relay_demo_continuo.py | 8 | (sem nota) | (sem nota) |
| ODT_RESERVA_FALLBACK_PCT | - | scripts/aceite_1_live_demo.py | 2 | Reserva de prazo para o fallback (Ultra no maximo pct% do restante, 10 a 90; Groq antes do Gemini sem ModelPolicy) | Remover a flag |
| ODT_RESUMO_FINAL | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 1 | (sem nota) | (sem nota) |
| ODT_RETENCAO_APAGA | - | scripts/run_backup_daily.py | 2 | (sem nota) | (sem nota) |
| ODT_ROTACAO_24H_7D | - | engine/ops/backup_rotacao_24h7d.py, scripts/run_backup_daily.py | 1 | (sem nota) | (sem nota) |
| ODT_RPC_DIR | - | scripts/gerar_evidencia_dry_instalado.py | 3 | (sem nota) | (sem nota) |
| ODT_RUN_ID | - | scripts/aceite_1_live_demo.py, scripts/dry_3b.py +2 | 5 | (sem nota) | (sem nota) |
| ODT_SALDO_JSON | `1` | engine/application/forex_demo_relay.py, engine/ops/saldo_json.py +2 | 3 | (sem nota) | (sem nota) |
| ODT_SALDO_ULTIMO | `1` | engine/application/forex_demo_relay.py, engine/ops/saldo_json.py +1 | 3 | (sem nota) | (sem nota) |
| ODT_SAUDE_LINHAS | `1` | engine/data/saude_linhas_fontes.py, scripts/launcher_demo_continuo.py | 2 | (sem nota) | (sem nota) |
| ODT_SAUDE_POR_AGENTE | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 2 | agente_<nome> no /saude (ligado no perfil) | Tirar do perfil |
| ODT_SAUDE_RUNNER | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_SELETOR_HISTORICO_DB | - | engine/agents/seletor_sombra.py | 1 | (sem nota) | (sem nota) |
| ODT_SELETOR_RECIBOS_DB | - | engine/agents/seletor_sombra.py | 1 | (sem nota) | (sem nota) |
| ODT_SELETOR_SOMBRA | `1` | engine/agents/seletor_sombra.py, scripts/aceite_1_live_demo.py +1 | 4 | (sem nota) | (sem nota) |
| ODT_SELETOR_SOMBRA_SIMBOLOS | - | scripts/aceite_1_live_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_SINTESE_RAPIDA_PRIMEIRO | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_SINTESE_TIMEOUT_ROTA_S | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_SONDA_CID | - | scripts/sonda_poc_cross_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_SONDA_GUARDA_SESSAO | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 1 | (sem nota) | (sem nota) |
| ODT_SONDA_PAUSA_CONTRATO | - | scripts/aceite_1_live_demo.py | 3 | Pausa da sonda entre contratos (fora do perfil) | Remover a flag |
| ODT_SONDA_PAUSA_CURTA | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 1 | (sem nota) | (sem nota) |
| ODT_SONDA_PAYOUT_ROD | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_SONDA_PIN | - | scripts/sonda_poc_cross_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_SONDA_SERVICE | - | scripts/sonda_poc_cross_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_SONDA_SESSAO_PROPRIA | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 0 | (sem nota) | (sem nota) |
| ODT_SONDA_USERNAME | - | scripts/sonda_poc_cross_demo.py | 1 | (sem nota) | (sem nota) |
| ODT_STAKE_CADEIA | - | engine/ops/flags_update1.py | 1 | (sem nota) | (sem nota) |
| ODT_STOOQ_FNG | `1` | scripts/aceite_1_live_demo.py, scripts/launcher_demo_continuo.py | 6 | (sem nota) | (sem nota) |
| ODT_TETO_FALLBACK_E12 | - | scripts/aceite_1_live_demo.py, scripts/gerar_evidencia_dry_instalado.py +1 | 2 | (sem nota) | (sem nota) |
| ODT_TETO_TOKENS_AGENTE | - | scripts/aceite_1_live_demo.py | 4 | Teto de tokens por agente (fora do perfil) | Remover a flag |
| ODT_TIMEOUT_AGENTE | - | scripts/aceite_1_live_demo.py, scripts/relatorio_pos_dry.py | 5 | Timeout por agente (depende dos dados da sonda; fora do perfil) | Remover a flag |
| ODT_TRADING_TIMES_CHECK | - | engine/data/saude_fontes.py, scripts/news_runtime_service.py | 4 | (sem nota) | (sem nota) |
| ODT_USO_POR_AGENTE | `1` | engine/agents/base.py, scripts/aceite_1_live_demo.py +1 | 1 | (sem nota) | (sem nota) |
| ODT_VOTOS_LOG_REAL | `1` | engine/storage/forex_agent_settlement_json.py, scripts/aceite_1_live_demo.py +1 | 5 | (sem nota) | (sem nota) |
| ODT_WARMING_UP_ESTADO | `1` | engine/application/forex_demo_relay.py, engine/ops/warming_up.py +2 | 4 | (sem nota) | (sem nota) |
| ODT_WORK_ROOT | - | engine/ops/coleta_publica_deriv.py, engine/ops/real_config.py +1 | 7 | (sem nota) | (sem nota) |
