# v22x36f - mapa fonte -> agente -> efeito no voto (gate final, decisão registrada)

Principio: nada isolado. Cada fonte, modulo e memoria chega em algum
agente e influencia a decisao; o que nao tem seta fica justificado.

| fonte/modulo | agente | efeito no voto | status |
| --- | --- | --- | --- |
| candles M1 Deriv (feed) | Kairo (analyst_technical) | voto CALL/PUT por placar ema/macd/adx/rsi (score>=2) | ligado |
| indicadores Kairo (ema/macd/adx/rsi) | Kairo aprendizado (numeric_learning) | peso por indicador modula confianca em [0.3,0.9] e fator redutor no peso do select; nunca gate | ligado (flag ODT_APRENDIZADO_NUMERICO) |
| returns M1 | Azathoth (timemachine MC) | voto se p>breakeven+0.03(+margem calibrada); margem extra so aperta | ligado (margem: flag ODT_APRENDIZADO_NUMERICO) |
| velas M1 ~2 semanas (Deriv read-only, paginas 5000 a 1 req/s, cache disco diario) | Azathoth (timemachine MC) | o MC amostra returns da janela longa (teto 25000; sem cache = janela curta do feed); NUNCA muda threshold nem gate | LIGADO (flag ODT_APRENDIZADO_NUMERICO; DONO, fila) |
| calendario Forex Factory | Tokei (entry_timer) | gate: bloqueia entradas em janela de alto impacto | ligado |
| calendario Forex Factory | Fumi (analyst_news) | calendar_events como contexto no pacote (par sem fonte oficial: GBP/MXN/PLN) | ligado (item 9) |
| fontes oficiais (7 bancos centrais) | Fumi (analyst_news) | voto direcional por noticia fresca | ligado |
| Myfxbook sentiment | Fumi (contexto) | myfxbook_sentiment no pacote forex_news_packet; leitura RO da tabela myfxbook_sentiment_snapshots, fail-closed; informativo, nunca voto | item 1 LIGADO (bb3aebb) |
| GDELT Doc | Fumi (contexto) | gdelt_articles no pacote; artigos 6h citando as moedas do par, max 5, ODT_GDELT_DOC_DB; informativo | item 1 LIGADO (bb3aebb) |
| FXNewsBias | Fumi (contexto) | fxnewsbias_context no pacote; JSON ODT_FXNEWSBIAS_JSON, summary sem scores, fail-closed >8h ou fora das 8 majors | item 1 LIGADO (bb3aebb) |
| calendario economico (economic_calendar_events, feed semanal FF) | Fumi (contexto) | economic_calendar no pacote; eventos das moedas do par, janela -2h/+24h, leitura RO fail-closed | item 1 LIGADO (bb3aebb) |
| proxy USD 5 pares | Atlas (analyst_context_score) | ajuste de confianca +-0.05 em pares USD | ligado |
| forca por moeda 25 pares | Atlas | ajuste +-0.05 em pares sem USD | ligado (flag ODT_ATLAS_MOEDAS) |
| acerto historico dos ajustes | Atlas calibrado | teto do ajuste 0.05*fator (0.5..1.0) | ligado (flag ODT_ATLAS_CALIBRA) |
| memoria liquidacao DEMO (agents-memory) | 6 LLMs | prompt_memoria_texto (historico proprio + semelhantes + licao) | ligado (flag ODT_APRENDIZADO_LLM) |
| memoria liquidacao (acerto por agente) | select | peso por agente global Beta [0.5,2.0] | ligado (etapa 3) |
| memoria liquidacao (acerto por agente NO PAR) | select | w=(1-a)*global+a*par, a=n/(n+20) | ligado (item 3) |
| memoria liquidacao (regime/sessao/moeda) | semelhanca | preferencia mesmo regime+sessao; cruzada por moeda completa | ligado (itens 2/4) |
| licoes pos-operacao (regra) | 6 LLMs | 1 linha 'licao:' no prompt | ligado (etapa 6) |
| sinais Tokei/Raiden/Atlas (controle_resumo) | results_summary | informativo no pacote; nunca voto | ligado (13:07) |
| ranking composto 25 pares | seletor | ESCOLHE o melhor par por borda (0.5 payout,0.3 sinal,0.2 historico) | ligado (etapa 4) |
| vol realizada janela longa M1 (cache Azathoth longo) | ranking composto | fator REDUTOR [0.5,1.0] no score do par (meia forca: 1-0.5*(1-base/rec)); vol recente <= base = 1.0; nunca promove par | LIGADO (flag ODT_APRENDIZADO_NUMERICO; DONO, fila) |
| knowledge.py (pre-treino repos) | 6 LLMs | trechos do papel no prompt | ligado |
| knowledge.py -> playbook M15 + checklist | 6 LLMs | prompt direcional com playbook consolidado + checklist do papel (linha FinGPT so no Fumi) | item 13a/b LIGADO (flag ODT_PRE_TREINO) |
| chart_study (+DI/-DI, stoch, Bollinger, padroes, pivos, Fibonacci, MTF M5/M15/H1) | Kairo (numerico) | sinais com peso aprendido (Beta, comeca neutro) modulam SO confianca; entry_discipline = 13c; LLMs de direcao recebem 20 velas OHLC + sinais (3/4) | grafico 2/4+3/4 LIGADO (flag ODT_GRAFICO); H1 LIGADO de verdade: velas H1 read-only da Deriv (_h1_atualiza, cache 30min, fail-closed) alimentam o mtf_trend; os sinais do grafico entram na MESMA media do fator redutor do Kairo no select (clamp 0.5-1.0, nunca gate/quorum/direcao, sem dupla contagem com o peso por agente - decisão registrada) |
| confianca baixa -> pular entrada | (desligado) | NAO liga no instalador (excecao aprovada 13:11) | OFF por decisao |
| estudo de base M15 longo (~52 dias, Deriv read-only, cache disco, recalculo diario) | Kairo (numerico) | taxa historica por celula (hora GMT x sinal) vira prior do Beta dos pesos (limitado a PRIOR_OPS=30; split 80/20, N>=30/10); so modula confianca/peso redutor, nunca gate | LIGADO (ODT_GRAFICO ou ODT_APRENDIZADO_NUMERICO; decisão registrada) |
| estudo de base M15 longo (resumo) | 5 LLMs de direcao (favor/contra/debates/synthesis) | base_study_summary no contexto (texto informativo, aviso "NAO e garantia"); injetado fora das source_keys (ausente = byte-identico) | LIGADO (flag ODT_GRAFICO; decisão registrada) |
