# Como o robo decide (forex, af949326, so leitura)

Fonte: codigo do commit af949326, lido, NAO executado. Cada afirmacao traz
arquivo:linha. "HIPOTESE" = nao provado no codigo lido. Numeros de linha
sao do af949326; em outros commits podem mudar.

> Frente 1 (11 agentes votando): news, volatilidade, contexto e
> entry_timer votam CALL/PUT/ESPERAR como os demais; ESPERAR e voto
> deliberado com dados e sem vantagem direcional (presenca no quorum,
> nunca direcional) e abstencao so acontece sem dados, com motivo.
> O quorum direcional conta os 11; a flag antiga de so-8-direcao saiu
> do perfil do launcher e do seletor. As secoes abaixo descrevem o
> desenho anterior (snapshot).

## 1. Quem existe e quem vota

- Roster de 11 ids: favor, contra, analyst_technical, analyst_volatility,
  analyst_news, entry_timer, timemachine, analyst_context_score, synthesis,
  multiround_debate, risk_debate (engine/agents/directional_contract.py:9).
- 9 VOTANTES = os 11 menos entry_timer e analyst_context_score
  (engine/application/forex_decision_evidence.py:14).
- 8 de DIRECAO = os 9 votantes menos analyst_volatility
  (engine/agents/directional_selection.py:118-122). Sao: favor, contra,
  analyst_technical, analyst_news, timemachine, synthesis,
  multiround_debate, risk_debate. Time Machine e o tecnico VOTAM.
- Filtros (nao votam direcao): analyst_volatility (comentario do codigo
  o chama Raiden, directional_selection.py:112-116), entry_timer e
  analyst_context_score. HIPOTESE: os nomes Tokei/Atlas correspondem a
  entry_timer/analyst_context_score (pareamento por exclusao de VOTERS e
  pelo comentario; mapa id->nome nao lido).
- Lado do voto forex: CALL ou PUT (directional_contract.py:11).
- "9" so existe como roster VOTERS (inclui o filtro de volatilidade). A
  regra de quorum conta os 8 de direcao.

## 2. Quorum (portao de presenca)

Calculo (directional_selection.py:118-123):
- A = votos disponiveis com confianca > 0 entre os 8 de direcao.
- B = abstencoes registradas (presenca, nunca voto), codigos em
  ABSTAIN_CODES = abstain, no_fresh_news, collect_timeout, agent_error
  (directional_contract.py:19-20; contagem em directional_selection.py:
  101-104).
- SEM a flag: quorum_ok = A >= 7 OU (A >= 6 E A + B >= 8) (linha 123).
- COM ODT_QUORUM_5DE8=1: quorum_ok = A >= 5 (linhas 128-129). B nao
  entra nessa variante.
- O launcher seta ODT_QUORUM_5DE8='1' (scripts/launcher_demo_continuo.py:
  559). Logo, DRY/soak lancado pelo launcher usa 5 de 8. O runner le a
  mesma env (scripts/aceite_1_live_demo.py:10258-10260).
- Falhou o portao: resultado NO_TRADE_QUORUM (directional_selection.py:
  141).
- Rotulo antigo: Selection.version forex_selection_v1_margin10_quorum7
  (directional_selection.py:64) continua dizendo "quorum7" mesmo com a
  flag; e so nome, nao muda a regra (HIPOTESE: nada o usa para decidir).

## 3. Regra de direcao (depois do quorum)

NAO e unanimidade. E maioria ponderada com margem
(directional_selection.py:133-144):
- Pontuacao CALL e PUT = soma dos pesos dos agentes DISPONIVEIS (em
  policy) que votaram cada lado. No forex conta o peso, nao peso x
  confianca (linha 133-136; fora do forex multiplica pela confianca).
- Vencedor = lado de maior pontuacao. Empate exato: NO_TRADE_TIE (143).
- Margem = topo menos segundo. Limiar = 10% x soma dos pesos dos agentes
  disponiveis (linhas 137-138). Margem < limiar: NO_TRADE_MARGIN (144).
- Senao: o lado vencedor (CALL/PUT) e a decisao (linha 147).
- Pesos forex_v1 aceitos de 0.5 a 2 (linhas 27-39). HIPOTESE: pesos
  efetivos iguais (comentario do codigo); nao li os pesos de domingo.
- HIPOTESE: o filtro analyst_volatility, se disponivel, entra no
  denominador (policy = todos os disponiveis, linha 109) sem somar a
  CALL/PUT. Nao testado.
- Exemplo com pesos iguais (HIPOTESE de pesos): 5 presentes 4x1 = margem
  60% passa; 3x2 = 20% passa; empate ou margem < 10% bloqueia.

## 4. Motivos de nao entrar (existentes)

Do seletor: NO_TRADE_QUORUM, NO_TRADE_TIE, NO_TRADE_MARGIN
(directional_selection.py:141-144); CONSENSUS_WAIT no caminho nao-forex
(linha 145). O host reconhece os tres NO_TRADE_* (engine/jobs/
forex_demo_host.py:556).
Por agente ausente: ABSENCE = missing, timeout, quota_exceeded,
model_unavailable, invalid_response, not_applicable, analyzing,
no_news_for_synthetic, mais ABSTAIN_CODES e news_stale
(directional_contract.py:12,19-24). news_stale = falha real de coleta de
noticia e NAO conta como presenca no quorum (comentario em
directional_contract.py:21-23).
Telemetria no cycle-log (scripts/aceite_1_live_demo.py:10249-10260,
chaves em 9244-9245): margin, scores, quorum (contagem legada de
presencas), quorum_dir (votos CALL/PUT entre os 8, funcao
_quorum_dir_telemetria, linhas 3743-3752), quorum_limiar_dir (5 ou 7),
quorum_regra ('5de8' ou 'legado').
NAO achei um campo unico "motivo de nao entrar" separando 'faltou voto'
(N missing e quais) de 'discordancia' (contagem long/short). HIPOTESE:
nao existe; item do Pacote 5 (derivar de NO_TRADE_QUORUM x MARGIN/TIE).

## 5. Cuidados

- Com 5 de 8 e 3 agentes ausentes os 5 restantes NAO precisam concordar
  todos; o portao e A >= 5 e a margem de 10%.
- Ausencia de voto (timeout, resposta invalida, quota) derruba A. Medir
  votos faltando por agente vale mais que ajustar estrategia (relay do
  decisão registrada).
- Este documento nao prova comportamento em tempo de execucao; so
  leitura de codigo. Windows nao se aplica (logica pura).
