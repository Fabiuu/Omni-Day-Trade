# v22p: auditoria dos 11 agentes no contexto do runner do teste 1

Pedido: dono (22/11). Regra: todo agente cujo
insumo falta "por construcao" no runner vota unavailable e o teste 1
nao tem os 11 agentes de verdade. Mecanica: base.py devolve
unavailable/'missing' sem chamar o modelo quando qualquer source_key
falta no contexto (faltando = primeira chave ausente ou vazia).

Lista final: agente -> insumo -> presente sim/nao (arquivo:linha).

| Agente | Papel | Insumo | Fonte no runner | Presente |
|---|---|---|---|---|
| Hikari | favor | indicators + synthesis_vote | pool do _feed_contexts + orchestrator.py injeta synthesis_vote do envelope (apos synthesis) | sim |
| Yami | contra | indicators + synthesis_vote | idem | sim |
| Kairo | analyst_technical (numerico) | indicators | pool (>=50 candles fechados; fail-closed, nao construcao) | sim |
| Raiden | analyst_volatility (numerico) | indicators + close + regime | pool (regime via detect_regime do engine) | sim |
| Fumi | analyst_news | forex_news_packet | NAO existia: FIX v22p _injeta_noticias_forex (env ODT_FOREX_NEWS_DB, SQLite do NewsRuntime somente leitura, mesmo pacote do app geral) | sim (opt-in) |
| Tokei | entry_timer | leituras de papel (role_readings) | collect_context_role_inputs + FFCalendarRuntime proprio do runner (fetch direto do calendario FF, fail-closed) | sim |
| Azathoth | timemachine (numerico) | returns + duration_s + granularity_s + gross_payout | pool + sonda read-only de proposal (so le payout; falha = abstencao) | sim |
| Atlas | analyst_context_score | usd_context | NAO existia (stub None): FIX v22p _atlas_usd_atualiza (env ODT_ATLAS_USD_FEED, 2 candles M1 dos 5 pares FRX via conexao publica efemera, usd_proxy_context) | sim (opt-in) |
| Fogueira | synthesis | specialist_votes | orchestrator.py build_forex_specialist_packet do envelope | sim |
| Hibana | multiround_debate | indicators | pool | sim |
| Mamoru | risk_debate | indicators | pool | sim |

Outros candidatos a "unavailable por construcao" verificados, sem fix
necessario:
- memory_package: memory_enabled default OFF no runner; quando ligado,
  o provedor real v18 existe e e ligado ao orchestrator. Nao bloqueia.
- regime None: so em falha do classificador (fail-closed, nao construcao).
- synthesis_vote ausente quando synthesis indisponivel: encadeamento
  por design (favor/contra so votam com sintese real).
- O dict feeds compartilhado (pump, schedules, feed-tick-watch) ficou
  byte-intacto: o fix do Atlas NAO adiciona feeds (contrato de tick
  do controlador externo preservado).

Os dois fixes sao opt-in por env (default OFF = legado 056 byte-
identico). O DRY + BUY novos rodam NESTE commit com as duas envs
ligadas.

## Evidencia do DRY 056 (1o ciclo, 00:14:02 UTC, borda 1795392840)

Via Driver 21:14-21:17 (arquivo 056-firstcycle-detail): quorum 0,
approved=false. Detalhe por agente:
- Fumi (analyst_news): missing (sem forex_news_packet, por construcao no
  056) -> fix v22p ODT_FOREX_NEWS_DB.
- Kairo/Raiden (technical/volatility): missing_source field=indicators.
  Causa: runner FRIO na abertura — 13 candles acumulados ao vivo desde
  00:01 UTC; indicadores exigem >=50 fechados -> fix v22p
  ODT_FEED_WARMUP (historico M1 no start, gap de FDS cortado).
- Azathoth (timemachine): not_applicable, returns_short (returns_n=13).
  gross_payout 1.79, duration_s 900, granularity_s 60 PRESENTES (sonda
  OK). Mesma causa do frio -> mesmo fix.
- Atlas: usd_unavailable (stub None) -> fix v22p ODT_ATLAS_USD_FEED.
- Fogueira/Hikari/Yami/Hibana/Mamoru: missing EM CADEIA (especialistas
  sem insumo -> specialist_votes/synthesis_vote ausentes; debates sem
  indicators). Sem fix proprio: sobem com o aquecimento.
- Tokei: CLEAR (cache FF 75 eventos, sessao sydney/tokyo, 0 eventos na
  janela) — funcionando de verdade no 1o ciclo.

Bug 2 (loop da borda): 122 linhas em 20s (~3 coletas/s) na MESMA borda
21:15, sem chamada LLM. Causa raiz: o caminho DRY puro (sem smoke/panel)
NAO marcava _entries_puladas apos no_quorum (os caminhos smoke/panel
marcavam; o planejador pula bordas marcadas). Fix v22p: decisao unica
por borda — _entries_puladas.add(entry_s) tambem no caminho DRY puro
(a idempotencia por ativo/entry_s ja existia; decisão registrada). Teste:
tests/test_v22p_noquorum_boundary.py (3 bordas, 1 coleta por borda, 0
ordens). Hipotese do aquecimento em confirmacao pelo Driver (056 segue
rodando 1-2 ciclos para ver os indicadores aparecerem com o tempo).

## Envs do commit (todas default OFF = legado 056 byte-identico)

- ODT_FOREX_NEWS_DB=<path do SQLite do NewsRuntime> (Fumi)
- ODT_ATLAS_USD_FEED=1 (Atlas)
- ODT_FEED_WARMUP=1 (aquecimento M1 no start)

O DRY + BUY novos rodam NESTE commit com as tres ligadas.
