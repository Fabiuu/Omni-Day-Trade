# Auditoria R_100 (etapa 4)

Varredura completa das citacoes a `R_100` na main: 270 arquivos,
1.500 linhas. Conclusao: quase tudo e funcionalidade viva, guarda de
rejeicao, fixture de teste, ferramenta classificada ou historico
registrado. Residuo morto removivel sem perder casos de teste e
pouco; o resto fica, pelos motivos abaixo. Corte fundo do caminho
sintetico e decisao do dono (ver "Decisoes pendentes"), porque
apagaria milhares de casos da suite e funcionalidade fiada.

## Removido nesta etapa

- `.env.example`: `DERIV_SYMBOLS=R_100` virou `frxEURUSD` (universo
  vivo e forex; o coletor publico forca o escopo proprio em
  `engine/coletor.py`, entao o exemplo so induzia dev ao simbolo
  aposentado).
- `engine/data/deriv_client.py`: comentario obsoleto e deslocado
  ("Allow any symbol, not just R_100") sobre a checagem de epoch,
  contradizendo a allowlist logo acima.
- `engine/agents/knowledge.py`: duas frases de conhecimento dos
  papeis citavam `R_100` nominalmente; generalizadas para
  "sintetico" / "ativo operado", mesmo significado.

## O que fica e por que

- **Coletor publico (vivo)**: `engine/coletor.py`,
  `engine/collector_work.py`, modo publico de
  `engine/data/tick_recorder.py` (chave `public_options_R_100_v1`),
  `engine/data/current_public_contract.py`,
  `engine/data/current_public_stream.py`,
  `engine/relay/public_capture.py`, `engine/data/candle_import.py`,
  `PUBLIC_APPROVED_SYMBOLS` em `engine/data/deriv_client.py`
  (universo forex de 25 pares + `R_100` so para o escopo publico),
  scripts `capture_deriv_public.py`, `validate_capture.py`,
  `pilot_current_public_stream.py`, `download_deriv_candles.py`,
  `test_deriv_connection.py` e referencias em `portable/`
  (launcher, offline_check, build_windows, manifesto). E frente
  fiada (bandeja Windows, manifesto do instalador), sem token e sem
  ordem; cortar e decisao de produto, nao limpeza.
- **Caminho sintetico do motor (vivo em codigo)**:
  `engine/data/market_domain.py` (`DEFAULT_BINARY_SYMBOLS`),
  default `deriv_symbols` em `engine/config.py`, ramo nao-forex do
  `engine/orchestrator.py`, `engine/jobs/demo_execution_harness.py`,
  `engine/jobs/paper_cycle.py`, `engine/jobs/ecosystem_health.py`,
  `engine/backtest/*`, analistas sombra em
  `engine/agents/analysts.py` (ramo sintetico retorna
  `external_*_not_applicable`). Remover apaga comportamento provado
  por milhares de casos; incompativel com "sem perder casos".
- **Escopo focado da API (desenho)**: `_evaluation_scope` em
  `engine/api/main.py` escopa a visao `focused` em
  `synthetic_index/R_100/demo` para nao contaminar o placar com
  legado/paper; visao `legacy` e explicita. Com o universo forex
  vivo, a visao focada esconde votos forex: trocar o escopo (um
  simbolo so, contra 25 pares) e decisao de produto.
- **Guardas de rejeicao (vivas)**: `engine/data/forex_sentiment.py`,
  `engine/data/multi_par_politica.py` (`sintetico_proibido`),
  `engine/storage/continuo_status.py`, opt-ins `extra_symbols` em
  `engine/data/deriv_demo_readonly.py`,
  `engine/data/forex_public_feed.py`, `engine/risk/manager.py`,
  `engine/data/forex_context_role_provider.py`,
  `engine/agents/forex_context_roles.py`,
  `engine/data/history_normalization.py`. Citam `R_100` como exemplo
  do que e recusado ou do opt-in de ensaio; apagar enfraquece a
  guarda e apaga o registro da decisao.
- **Modulos classificados**: conforme
  `docs/CLASSIFICACAO_MODULOS_SEM_IMPORT.md` e
  `docs/REVISAO_MODULOS_FALTANDO_LIGACAO.md` —
  `engine/backtest/paper_rise_fall.py` (ferramenta de teste),
  `engine/backtest/collector_sqlite_harness.py` (ferramenta),
  `engine/ui/homologacao.py` (ferramenta),
  `engine/relay/browser_fallback_guard.py` (manter preparado),
  `engine/data/public_research_contract.py` (legado marcado parado,
  em `docs/MODULOS_LEGADO.txt`). A classificacao registrada manda
  manter; remover contradiz a decisao e perde os testes deles.
- **Testes (185 arquivos, 1.261 linhas)**: `R_100` e o simbolo de
  fixture padrao e tambem o alvo das provas de rejeicao/isolamento
  de sintetico. Trocar em massa e churn com risco de golden sem
  ganho; apagar perde casos.
- **Historico e operacao**: `docs/` (20 arquivos), `tasks/`,
  `references/`, `ops/` (scripts de ensaio pinados por guardas de
  teste), `scripts/nodeids_baseline.lst`,
  `.github/ci/checkout_report.py` (regex de artefato de coleta),
  painel legado em `web/app/config/config-extras.tsx`
  (`shadow/structure?symbol=R_100`, coerente com o dominio binario
  que o endpoint aceita). Registram decisoes e ensaios passados.

## Decisao final (autonomia concedida)

1. Coletor publico sintetico: MANTER. Sem token, sem ordem, frente
   Windows fiada (bandeja/manifesto); nao e caminho de compra.
2. Caminho sintetico do motor: MANTER como ferramenta/paper/
   backtest provada. Cortar apagaria milhares de casos da suite,
   incompativel com o rito de nao perder casos; producao viva e
   forex e sintetico e recusado na politica multi-par.
3. Visao `focused` da API: MANTER como escopo legado explicito
   (nao contaminar placar); visao viva do painel e o relay forex.
4. Simbolo de fixture dos testes: MANTER. E o alvo das provas de
   rejeicao/isolamento de sintetico; troca em massa e churn sem
   ganho.
5. Default vivo removido: `deriv_symbols` em `engine/config.py`
   passa de `R_100` para `frxEURUSD` (universo vivo); sintetico so
   por opt-in explicito de ferramenta/ensaio.

## Modulos (164 classificados)

- Funcao real ativa via script/ferramenta/ativo fora das raizes:
  ja ligados pelo consumidor real (classificacao em
  `docs/CLASSIFICACAO_MODULOS_SEM_IMPORT.md`); nada a fiar.
- MANTER PREPARADO sem consumidor seguro: bridge/UI Windows,
  caminho de compra, setup/primeiro uso e frente de memoria sem
  consumidor. Ligar as cegas (principalmente caminho de compra)
  seria pior que manter preparado e testado; ficam listados na
  classificacao, por frente, para a etapa propria de cada um.
- Lixo candidato: os 29 listados na classificacao (26 legado
  parado + 3 coberto/duplicado), SOMENTE lista: nenhum apagado
  sem conferencia modulo a modulo, porque apagar perde os testes
  deles e contradiz o rito de nao perder casos.

## Decisoes pendentes do dono (fora desta etapa)

1. Aposentar o coletor publico sintetico (frente Windows) ou manter
   como coleta publica sem token.
2. Cortar o caminho sintetico do motor (orchestrator nao-forex,
   `market_domain`, default de `config.py`, harness/paper) aceitando
   a perda massiva de casos de teste correspondente.
3. Redefinir a visao `focused` da API para o universo forex.
4. Trocar o simbolo de fixture dos testes em massa.

Sem essas decisoes, o residuo morto e o removido acima; o restante
e vivo, guarda, ferramenta classificada ou historico.
