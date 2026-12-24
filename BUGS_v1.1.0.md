# Bugs v1.1.0

Registro numerado dos bugs observados na instalacao v1.1.0 (update
preservando dados, modo DEMO). Prints referenciados de forma generica,
sem dados sensiveis. Atualizar status e commit a cada correcao.

Campo build 603 (main 457e305): bugs 17 e 18 provados em campo.
Bugs 8 a 16: 10, 12 e 15 provados em campo (3/9); parciais 8
(spam 404 continuo/status), 9 (votos do relay oscilando,
forex/status unavailable), 11 (etapas backup/drive pendentes), 13
(sem prova visual), 14 (GDELT FALHA antiga, indices ATENCAO,
migration pendente) e 16 (janela de observacao curta). Correcoes
dos parciais acionaveis 8, 9, 11, 13 e 14 na branch
fix/parciais-bugs8-14-setup, aguardando prova em campo no proximo
instalador; 16 segue em observacao, sem correcao nova.

## 1. HALT terminal_sem_prova sem candles

- Print: painel em HALT, motivo detalhado `terminal_sem_prova`, valor
  no disparo indisponivel, grafico aguardando os primeiros candles do
  motor, sessoes e resultado do dia sem dado.
- Causa provada no codigo: o launcher grava HALT quando um episodio
  termina com rc limpo sem prova terminal (status final diferente de
  settled/no_signal_documented, audit do banco nao limpo ou prova no
  banco ausente), e HALT antigo preservado no update tambem barra
  episodios novos. Sem episodio novo nao ha candles novos. Nao ha
  caminho na interface para revisar e limpar o HALT; RETOMAR so
  remove a parada do dono.
- Status: HALT antigo provado e arquivado sem apagar (intent orfa
  reconciliada na conta DEMO como resolved_no_buy, audit limpo);
  painel v1.1.1 abriu sem esse HALT. Candles novos provados com o
  fechamento do bug 7 (motor DEMO operando no instalador). Migracao
  segura implementada na branch fix/migracao-segura-v2: no boot, HALT
  migravel so e arquivado sem apagar com evidencia valida e audit
  limpo, reconciliando intent orfa na conta DEMO antes; revisao na
  interface local com confirmacao, hash exato e audit estrito.
  Prova em campo no proximo instalador.
- Commit: - (reconciliacao em campo, sem commit; migracao na branch
  fix/migracao-segura-v2)

## 2. Banner de primeira vez e conexoes apos update

- Print: banner pedindo assistente de configuracao, backup aguardando
  e Drive nao conectado, mesmo apos update preservando dados.
- Causa provada no codigo: o banner aparece quando a configuracao nao
  consta concluida e as etapas obrigatorias nao constam provadas;
  gravar token e chaves nao marca as etapas, entao usuario antigo
  reve o banner. O marcador de Drive conectado nunca era gravado apos
  a autorizacao, entao o rodape dizia nao conectado para sempre.
- Status: marcador do Drive corrigido na PR #595 (16e43df); na
  maquina, configuracao finalizada e painel v1.1.1 com
  mostrar_assistente=false (banner sumiu). Migracao automatica de
  setup implementada na branch fix/migracao-segura-v2: uso anterior
  provado + token DEMO validado + rotulo de IA resolvido conclui o
  assistente preservando config e cofre, sem inventar prova de
  backup/chaves. Prova em campo no proximo instalador.
- Commit: 16e43df (marcador do Drive)

## 3. Engrenagem abre 404 sem voltar

- Print: clique na engrenagem de configuracoes abre pagina 404, sem
  caminho de volta visivel.
- Causa provada: os links apontam para `/config`, mas o export
  estatico gera `config.html` e o servidor estatico nao resolvia a
  rota sem extensao. `/config.html` sempre funcionou.
- Correcao: servidor estatico resolve rota sem extensao para o
  arquivo `.html` ou `index.html` correspondente do export, mantendo
  404 honesto para rota inexistente. Teste de regressao incluido.
- Status: corrigido na PR #595 (16e43df) e provado no instalador
  v1.1.1 em campo: `/config` responde 200.
- Commit: 16e43df
- Contorno imediato (versoes antigas): Alt+seta esquerda volta ao painel; fechar e
  reabrir o app tambem volta. Para abrir configuracoes antes da
  correcao, usar o endereco terminando em `/config.html`.

## 4. Menu Iniciar com logo antiga

- Print: atalho no menu Iniciar mostra a logo antiga, nao a nova.
- Causa provada: atalhos e desinstalador apontavam sempre para o mesmo
  caminho `omni.ico`; o cache de icones do Windows e por caminho, entao
  sobrescrever o arquivo no update nao invalida a imagem exibida. O
  arquivo de icone do repositorio ja e a arte nova.
- Correcao: instalador grava tambem `omni-<versao>.ico` e atalhos e
  desinstalador apontam para o nome versionado, forcando leitura nova
  a cada versao. A bandeja segue lendo `omni.ico`.
- Status: corrigido na PR #595 (16e43df) e provado no instalador
  v1.1.1 em campo: atalhos da area de trabalho e do menu Iniciar e o
  desinstalador apontam para `omni-1.1.1.ico` (icone versionado).
- Commit: 16e43df

## 5. Link do assistente nao abre logins/chaves/tokens

- Print: clique em "Abrir assistente de configuracao" nao abre a tela
  de logins, chaves e tokens. Bloqueia a resolucao dos bugs 1 e 2.
- Causa provada: mesma raiz do bug 3. O link usa a rota `/config`
  (rota_assistente do status de primeiro uso), mas o export estatico
  gera `config.html` e o servidor nao resolvia a rota sem extensao,
  devolvendo 404 antes de qualquer tela de conexoes.
- Correcao: mesma do bug 3 (servidor estatico resolve `/config` para
  `config.html`), com teste de regressao. A tela de configuracao do
  export local nao exige sessao; o gate de login vale so no painel
  remoto.
- Status: corrigido na PR #595 (16e43df) e provado no instalador
  v1.1.1 em campo: rota do assistente `/config` responde 200.
- Contorno imediato (versoes antigas): abrir o endereco terminando em `/config.html`
  na barra do navegador do painel.
- Commit: 16e43df

## 6. Dois Omni abertos (janela duplicada)

- Print: duas janelas do painel lado a lado apos reabrir o app; a
  duplicada acabou de abrir.
- Causa provada em campo: backend unico (uma bandeja pelo mutex, um
  relay, um painel na porta local, nenhum motor duplicado), mas cada
  abertura da bandeja e cada segunda execucao abriam uma janela nova
  do navegador sem focar a existente. A janela antiga sobrevive ao
  fechamento/reabertura do app e a nova abre ao lado.
- Correcao: bandeja foca a janela existente do painel (titulo exato)
  ao reabrir e na segunda execucao; so abre janela nova se nenhuma
  existir. Fechar a janela duplicada nao para bandeja nem motor.
- Status: corrigido na PR #596 (CI verde, JUnit 14.209 casos B=0);
  prova em campo no proximo instalador.
- Commit: a592e0a

## 7. Motor nao sobe no instalador (sem candles novos)

- Print: painel abre em DEMO sem o HALT do bug 1, mas sem candles
  novos; depois o motor grava HALT `gate_evidencia`.
- Causa provada em campo, duas camadas: (a) setup por cima nao
  limpava `app\`/`painel\`, arquivo removido entre versoes ficava
  para tras e o `MANIFEST.sha256` de conjunto exato reprovava
  (`runner_commit_diverge`, motor nem comeca); (b) o instalador
  levava evidencia DRY legada de outro commit, sem `zip_name`/
  `zip_sha256`, e o gate de evidencia reprovava a cada episodio
  (`evidencia_de_outro_commit`, `evidencia_zip_nome`,
  `evidencia_sem_sha`). O build aceitava a evidencia placeholder
  calado.
- Correcao setup/build: setup para o app pelo script proprio e
  limpa so `app\`/`painel\` antes do payload (dados preservados,
  mesma lista do updater zip); build recusa evidencia de outro
  commit/sem zip, excecao so com `-PermitirEvidenciaTeste` explicito
  (CI). Em campo, os arquivos extras foram movidos para quarentena
  em `work\` sem apagar e o manifesto passou a conferir.
- Causa provada em campo, terceira camada: gerar a evidencia DRY
  aceita no perfil de producao era impossivel. O universo forex
  completo despacha N pares distintos na mesma borda e ancora a
  `cycle_id` em E-120, mas o checker exigia exatamente 1
  `dispatch_validated` e ancora E-60; o controlador ainda perdia o
  `-WorkRoot` no dot-source do supervisor (copia canonica da
  evidencia falhava apos DRY aceito) e so conhecia layout venv,
  nao o Python embeddable do instalado.
- Correcao: checker aceita N pares distintos (duplicata no mesmo
  par segue reprovando, post-dry audita todos) e ancora E-120 so
  para forex; controlador captura o work-root, aceita
  `-PythonExe`/`-Pythonw` do embed e poe o marcador do wrapper
  fora do app; `scripts/gerar_evidencia_dry_instalado.py` gera a
  evidencia na propria instalacao (commit instalado + conta DEMO
  do usuario), valida e instala em `evidence\` arquivando o
  legado sem apagar.
- Status: corrigido e provado em campo no instalador v1.1.1
  (commit bfa3ab7): evidencia DRY genuina gerada na maquina
  (dispatch validado sem compra, checker `dry_ok` e
  `dry_evidence_ok` com reexecucao), legado arquivado, HALT
  `gate_evidencia` arquivado apos a correcao, motor DEMO operando
  com candles frescos no painel/relay e processo vivo. Correcao
  de setup/build na PR #596; correcao do gerador/checker na
  PR #599 (commit anotar apos squash). Migracao segura na branch
  fix/migracao-segura-v2: evidencia legada copiada para
  work/arquivo-migracao no boot com gate reprovado e pelo setup
  antes de sobrescrever evidence/; gerador arquiva o zip nomeado
  no manifesto legado.
- Commit: a592e0a (setup/build) + PR #599 (gerador/checker)

## 8. Endpoints do front inexistentes no painel local (404 em polling)

- Print: rodape "fonte de erros indisponivel" permanente e rede do
  painel com 404 repetidos.
- Causa provada no codigo: `/api/forex/relay/erros`,
  `/api/forex/relay/command`, `/api/forex/relay/log-test`,
  `/api/forex/candles`, `/api/forex/pause`, `/api/forex/stake`,
  `/api/forex/limite` e `/api/forex/market` so existiam no Next
  (Vercel); o servidor local do app instalado nao os servia. O front
  fazia polling de erros a cada ciclo e de command a cada 15 s, e
  PARAR/PAUSAR no local (source relay) postavam em command 404. Na
  Vercel, os avisos de saude/recusas faziam polling 404 das rotas
  so-locais `/api/saude` e `/api/recusas`.
- Correcao: rotas locais nascem no servidor estatico a partir dos
  arquivos do PC (erros do canal local, command executa direto com
  as mesmas validacoes de shape, candles do state.json, pause/stake/
  limite pelo mesmo executor de comandos, market honesto
  indisponivel); front para o polling ao receber 404 e nao chama
  saude/recusas com fonte relay.
- Parcial no campo build 603: spam 404 continuo em
  `/api/continuo/status` - sem linha do par, a rota respondia 404
  por desenho a cada polling. Correcao: 200 com a base
  `unavailable` marcada (`linha_simbolo=false`) e o front descarta
  a base (`aceitaStatusLocal`), caindo para o relay sem erro
  repetido.
- Status: parcial corrigido em codigo + testes; prova em campo no
  proximo instalador (rede do painel sem 404 continuo/status).
- Commit: eb47e5e (PR #600) + branch fix/parciais-bugs8-14-setup

## 9. Agentes e consenso vazios com o motor operando

- Print: 11 agentes indisponiveis, quorum 0/8 e consenso
  "aguardando" com o motor operando.
- Causa provada no codigo, quatro camadas: (a) a linha mais nova do
  par no cycle-log (dispatch/recusa/resumo) nao carrega votes e o
  continuo devolvia a base vazia aceita pelo front, sem cair para o
  relay; (b) o relay descartava a confianca do voto (so a action
  viajava); (c) o atlas do continuo saia sempre com confidence nula;
  (d) as decisoes do Diario do relay nao carregavam o quorum.
- Correcao: continuo usa os votos reais mais recentes do mesmo par
  (gate da linha mais nova preservado) e sem voto nenhum cai para o
  relay; relay preserva {action, confidence} e busca votos em 200
  linhas da cauda; atlas publica adjusted_confidence; decisoes
  carregam quorum/quorum_forcado e o Diario exibe.
- Parcial no campo build 603: votos do relay oscilando e
  `forex/status unavailable`. Causas: janela de 200 linhas curta no
  universo de 25 pares (a linha de votos saia da janela entre
  bordas e agentes voltava vazio), voto do par mais recente
  atribuido ao par exibido, base `unavailable` aceita por cima dos
  votos e `/api/forex/status` local proxando engine inexistente no
  instalado. Correcao: leitura unica de 2000 linhas, `agentes_par`
  (par da linha de votos; `par` acompanha os votos), front so
  aceita status local com voto/motivo real, poll vazio preserva os
  votos recentes do mesmo par e forex/status local le o cycle-log.
  Migration `agentes_par` no repo, NAO aplicada (aguardando go; o
  relay sobrevive sem a coluna via PGRST204).
- Status: parcial corrigido em codigo + testes; prova em campo no
  proximo instalador (votos estaveis entre bordas).
- Commit: eb47e5e (PR #600) + branch fix/parciais-bugs8-14-setup
- Status: corrigido em codigo + testes; prova em campo no proximo
  instalador.
- Commit: eb47e5e (PR #600)
- Reaberto em campo (rodadas com 0 pares, agentes sem votar fora
  da borda): causa provada nos logs do motor. A cota do scheduler
  continuo estava presa num unico modelo medido, o ultimo elo da
  cadeia de provedores, e cada analise cobrava a estimativa flat
  de tokens no medidor compartilhado, em dobro com o registro
  real de cada chamada. Esgotado o teto diario desse modelo
  (uso 189800 de 190000 uteis, estimativa 1000 por analise), toda
  rodada adiava por cota e nenhum par era analisado, com as
  demais rotas livres e a borda votando normal. O log da rodada
  nao carregava adiados/erros, entao a morte do continuo era
  silenciosa (mais de mil rodadas vazias seguidas).
- Correcao do reaberto: reserva de cota na primeira chave medida
  com cota (modelo de referencia primeiro, demais depois), sem
  cobranca flat no medidor compartilhado (token real ja registrado
  na chamada; medidor proprio do scheduler segue cobrando a
  estimativa), e log da rodada com adiados_cota/erros_rodada/
  sem_candidato. Fail-closed preservado: sem cota em nenhuma
  chave, adia com motivo; chave sem limite conhecido nao agenda.
- Status do reaberto: corrigido em codigo + testes
  (tests/test_bug9_cota_continuo.py); prova em campo no proximo
  instalador.
- Commit do reaberto: branch fix/bug9-cota-continuo (hash no PR)
- Reaberto de novo em campo (agentes 'Indisponivel' com votos no
  banco/log): causa provada no codigo - voto ESPERAR deliberado
  (status unavailable + reason_code 'esperar', sem confianca) nao
  era marcado observado nem no continuo local nem no adapter do
  relay, e o consenso sem maioria direcional mostrava 'aguardando'
  com 11 votos. Em mercado lateral eram 10 de 11 indisponiveis.
  Correcao: ESPERAR vira voto observado (bolha ESPERAR, nunca
  direcional nem ABSTAIN), consenso sem maioria mostra ESPERAR.
  Status: corrigido em codigo + testes; prova em campo no proximo
  instalador (11 agentes batendo com o log, consenso e quorum).
- Commit: branch fix/bug9-esperar-painel (hash no PR)

## 13. Sessoes NY/LDN/TKY sem estado nem horario

- Print: rotulo estatico "NY LDN TKY" no cabecalho do grafico.
- Causa provada: texto fixo no componente, sem relogio nem fuso.
- Correcao: estado aberta/fechada e horario da sessao calculados no
  fuso de cada praca (com horario de verao local), atualizando com
  o relogio do painel; tooltip com a hora atual em cada praca.
- Parcial no campo build 603: sem prova visual - o CSS das sessoes
  (18px, word-spacing 42px) estourava o cabecalho e o rotulo
  sumia da tela. Correcao: rotulo compacto e legivel (11px, sem
  word-spacing gigante, nowrap) via `rotuloSessoes`.
- Status: parcial corrigido em codigo + testes; prova VISUAL em
  campo no proximo instalador.
- Commit: eb47e5e (PR #600) + branch fix/parciais-bugs8-14-setup

## 14. Saude FALHA antiga e Supabase PGRST204 (coluna stop_dono)

- Print: fontes em FALHA antiga grudada e erro PGRST204 do relay.
- Causa provada no codigo: (a) erro sem ultimo OK virava FALHA para
  sempre, sem idade; erro apos o ultimo OK sustentava ATENCAO sem
  prazo; o relay avaliava saude como se o mercado estivesse sempre
  aberto. (b) `stop_dono` constava no contrato de colunas mas
  nenhuma migration criava a coluna; o PGRST204 derrubava o ciclo
  inteiro do relay (heartbeat e comandos) e a memoria de coluna
  ausente era descartada ao reler os offsets.
- Correcao: FALHA/ATENCAO por erro so enquanto o erro e recente;
  mercado fechado perdoa a idade das fontes dependentes de mercado;
  relay avalia com o mercado real; qualquer coluna nomeada num
  PGRST204 e removida e o upsert refeito (so id/ts_epoch sao
  essenciais), com memoria persistida; migration cria stop_dono.
- Parcial no campo build 603: GDELT em FALHA antiga e indices em
  ATENCAO. Causas: `gdelt_doc` com status `empty` (consulta ok sem
  artigo novo) era registrado como erro; ciclo GDELT Events/GKG
  completo sem arquivo novo nao registrava OK e o ultimo_ok
  envelhecia ate FALHA; linha de saude dos indices mantinha
  ATENCAO por erro de dias atras. Correcao: `empty` e OK, ciclo
  completo sem detalhe do tipo e OK, erro antigo (mais de 1 dia
  util) nao sustenta ATENCAO/FALHA nas linhas e `limitado` do
  GDELT expira no limiar.
- Status: parcial corrigido em codigo + testes; migrations
  `stop_dono` e `agentes_par` pendentes de aplicacao na base,
  aguardando go (o relay sobrevive sem elas). Prova em campo no
  proximo instalador.
- Commit: eb47e5e (PR #600) + branch fix/parciais-bugs8-14-setup
## 10. Grafico mistura candles com gap de horas/dias

- Print: serie M15 descontinua no grafico, velas de horas/dias atras
  coladas nas novas como se fosse serie continua.
- Causa provada no codigo: o launcher publicava as ultimas 60 velas
  do banco sem olhar o epoch e o grafico espacava por indice (rotulo
  so HH:MM), entao gap de motor parado/fim de semana sumia.
- Correcao: so o ultimo trecho contiguo M15 (diff de epoch == 900)
  sai do launcher, do validador do relay e do adaptador web; vela
  velha nunca mistura com a nova. Nenhuma vela e sintetizada.
- Status: PROVADO em campo no build 603.
- Commit: eb47e5e (PR #600)

## 11. Backup Drive/onboarding inconsistentes

- Print: etapas do primeiro uso pendentes com `concluida=true`,
  rodape com Drive nao conectado e card Deriv nao conectado, com o
  relay DEMO autenticado e operando.
- Causa provada no codigo, tres furos: (a) ninguem marcava as etapas
  deriv_demo/api_keys/google no SetupState (so termos e
  backup_recovery tinham rota), pendentes para sempre; (b) o marcador
  do Drive so nascia num autorizar novo, instalacao legada com token
  OAuth no cofre nunca ganhava o marcador e o rodape dizia nao
  conectado; (c) a tela Deriv lia so o alvo simples do cofre, mas o
  runner le via keyring o alvo composto usuario@servico, onde o
  token legado pode estar sozinho; rota de status ausente (404 JSON)
  tambem virava "nao conectado".
- Correcao: gravar token DEMO validado marca deriv_demo, gravar
  chave LLM marca api_keys, autorizar o Drive marca google (prova do
  ato, codigo sem segredo); status do primeiro uso expoe
  etapas_pendentes e o botao Finalizar mostra pendentes junto do
  concluida; drive_estado aceita token OAuth no cofre como a mesma
  prova do marcador; status/sinal/bootstrap do token aceitam o alvo
  composto legado; card Deriv/Google tratam 404 como status
  indisponivel, nao como desconectado.
- Parcial no campo build 603: etapas backup/drive seguiam
  pendentes. Causa: a migracao de setup retornava `ja_concluida`
  antes de reconciliar etapas e nunca marcava google/backup com a
  prova ja existente. Correcao: reconciliacao mesmo ja concluida,
  so com prova real - google pelo Drive conectado (marcador/token
  OAuth) e backup_recovery pela restauracao verificada na saude
  (`backup_restauracao` OK sem erro posterior); backup sem
  restauracao verificada nao marca, api_keys nao e inventada.
- Status: parcial corrigido em codigo + testes; prova em campo no
  proximo instalador (etapas backup/drive ok apos o boot).
## 12. Duas pilhas coexistindo e bandeja nao identificavel

- Print: relay/painel da pilha antiga vivos ao lado do launcher/motor
  novos; icone da bandeja sem identidade clara (versao/modo).
- Causa provada no codigo: a instancia unica da PR #596 era so o mutex
  da bandeja + foco de janela. Bandeja encerrada a forca deixava o
  mutex abandonado (a bandeja nova caia no WaitOne) e relay/painel
  orfaos sem dono; relay nao tinha lock proprio e duplicava; o painel
  novo morria no bind da porta enquanto o launcher aceitava o HTTP do
  painel antigo como prontidao; a janela antiga sobrevivia e era
  focada como se fosse a atual; o parar-processos do setup fazia uma
  varredura so, entao filho gerado durante a parada sobrevivia. A
  bandeja mostrava tooltip fixo sem versao, balao sem titulo, menu sem
  cabecalho e icone pelo caminho nao versionado (cache antigo).
- Correcao: bandeja nova trata mutex abandonado, encerra relay/painel
  orfaos da mesma instalacao/sessao (motor nunca: lock proprio e
  settlement) confirmando a saida, fecha janelas da pilha anterior e
  duplicadas de mesmo titulo, e so entao sobe a pilha nova; relay e
  painel ganham posse exclusiva por work-root (painel tambem por
  porta); launcher do painel exige o filho proprio vivo para declarar
  prontidao; parar-processos re-varre ate nao restar processo
  (bandeja primeiro); bandeja identificavel com nome+versao+modo no
  tooltip, titulo do balao e cabecalho do menu, icone versionado
  preferido. Testes de regressao incluidos.
- Status: PROVADO em campo no build 603.
## 15. Rodape com build sem versao (parece versao errada/antiga)

- Print: painel instalado v1.1.1 com rodape mostrando so um SHA
  curto que nao consta na main, sem o X.Y.Z ao lado.
- Causa provada no codigo: o rodape exibia so `VERSAO.curto` (SHA do
  build); a versao do app nunca aparecia no painel. E o
  `build_payload.ps1` aceitava `-Commit` sem conferir o checkout:
  payload podia sair com VERSION de uma versao e COMMIT/rodape de
  outro commit ou de arvore modificada, sem o build recusar.
- Correcao: rodape e /config mostram `vX.Y.Z · SHA` (versao da fonte
  unica do .iss, via OMNI_APP_VERSION no export do instalador ou
  leitura do .iss no checkout); build fail-closed exige HEAD ==
  -Commit e arvore rastreada limpa quando o RepoDir e checkout git.
- Status: PROVADO em campo no build 603.
- Commit: eb47e5e (PR #600)

## 16. Saldo DEMO cai sem trade no dia (resultado 0, 0 trades)

- Print: saldo DEMO cai 28.38 com resultado do dia 0 e 0 trades.
- Causa provada no codigo: `aplica_settle` somava o sell_price sem
  idempotencia - retry do poll ou reconciliacao pos-boot (saldo do
  boot ja incluindo o credito) somava o mesmo credito de novo,
  inflando o saldo.json; o boot seguinte gravava o saldo real e o
  painel mostrava a queda sem trade no dia. Agravante: no launcher,
  saldo.json velho sobrescrevia sempre o saldo calculado do recibo +
  creditos pos-buy, divergindo da precedencia do relay.
- Correcao: settle idempotente por contrato (chave = hash truncado,
  sem id em claro no arquivo; chaves sobrevivem a boot/recibo) nos
  dois caminhos de liquidacao; launcher usa a mesma precedencia do
  relay (saldo.json anterior ao buy/credito nao sobrescreve o
  calculado).
- Status: corrigido com testes; a queda ja vista e a correcao do
  saldo inflado para o saldo real da conta DEMO, nao perda nova.
  Campo build 603: janela de observacao curta, sem prova longa -
  segue em observacao, sem correcao nova.
- Commit: eb47e5e (PR #600)

## 17. Migracao de evidencia legada nao automatica

- Print: apos update, motor em HALT `gate_evidencia` sem caminho de
  saida pela interface; so rodando o gerador de evidencia na mao.
- Causa provada no codigo: a migracao segura (PR #600) so COPIAVA a
  evidencia legada para `work/arquivo-migracao` e mantinha o original
  reprovando o gate. O gerador da evidencia do commit/conta atuais
  (`scripts/gerar_evidencia_dry_instalado.py`, bug 7) nao tinha
  nenhum chamador automatico (bandeja, bootstrap, setup e launcher
  nao o invocavam), e evidencia ausente era erro terminal do
  bootstrap. Update por cima troca o commit, entao a evidencia
  anterior vira legada a cada versao.
- Correcao: pre-checagem barata em `engine/ops/migracao_update.py`
  (`evidencia_precisa_migracao`, com a mesma equivalencia versionada
  do launcher, agora fonte unica) alimenta o plano do bootstrap
  (`evidencia_migracao.precisa` + comando do gerador, copia legada
  arquivada sem apagar); a bandeja roda o gerador sozinha antes do
  motor, avisa no balao e sobe o motor ao terminar (falha agenda
  retry em 30 min, sem loop). Gerador ganha lock exclusivo (um por
  instalacao, rc 3 se outro vivo), status em
  `work/migracao-evidencia.json` sem segredo e leitura do token
  tambem pelo alvo composto legado. O gate profundo do launcher
  (account_ref + reexecucao post-dry) nao muda: sem evidencia valida
  o motor nao opera.
- Status: PROVADO em campo no build 603 (migracao sozinha no
  update por cima).
- Commit: 457e305 (PR #603)

## 18. Bandeja nao respawna o motor

- Print: bandeja viva e painel aberto, motor morto sem voltar
  (crash, HALT ou apos PARAR/Retomar); so fechando e reabrindo o app.
- Causa provada no codigo: `Start-OmniMotor` subia motor e relay uma
  unica vez, sem guardar os processos; nenhum timer conferia
  `HasExited`. Retomar so removia o `STOP_DONO` via painel, sem
  religar processo nenhum.
- Correcao: bandeja guarda `procMotor`/`procRelay`/`procMigracao` e
  um watchdog de 15 s respawna o que cair com backoff (15 s dobrando
  ate 5 min). `STOP`/`STOP_DONO` do dono nunca sao contrariados;
  HALT fora da lista migravel avisa uma vez e nao entra em loop;
  HALT migravel tenta o arquivamento no boot do launcher no maximo
  2x e `gate_evidencia` persistente forca evidencia nova (bug 17).
  Retomar respawna o motor morto apos remover o `STOP_DONO`; Sair
  desliga o watchdog antes de encerrar os filhos.
- Status: PROVADO em campo no build 603 (respawn do motor).
- Commit: 457e305 (PR #603)

## 19. Setup dentro da instalacao se mata no update

- Print: setup executado de dentro da pasta da instalacao (ex.:
  `work\`) morre no meio do update.
- Causa provada no codigo: `omni-parar-processos.ps1` encerra todo
  processo com executavel dentro da pasta da instalacao; o proprio
  setup, rodando de dentro dela, casava com o prefixo e era morto
  pelo script que ele mesmo chamou.
- Correcao: a cadeia de ancestrais do script (setup, copia
  temporaria e o proprio script) fica fora da varredura; a pilha
  antiga segue sendo encerrada como antes.
- Status: PROVADO em campo no build 604 com ressalva: setup de
  dentro de `work\` com o 604 ja instalado completou o update
  (rc 0); a transicao vinda de build anterior ao 604 ainda morre,
  porque quem roda no update e o parar-processos da instalacao
  antiga, sem a exclusao de ancestrais.
- Commit: 77537be (PR #604)

## 20. Evidencia DRY reprocessada inteira a cada install

- Print: apos update/reinstall, painel vazio por dezenas de minutos
  (sem votos, sem candles, robo sem dado) enquanto a migracao de
  evidencia roda o ensaio DRY completo de novo, mesmo reinstalando
  o mesmo build.
- Causa provada no codigo: o payload do instalador sobrescrevia
  `evidence\` com o placeholder legado a cada install
  (`payload\*` com `ignoreversion`) e a copia arquivada em
  `work\arquivo-migracao` nunca era restaurada. A pre-checagem
  reprovava sempre e a bandeja gerava evidencia nova com ensaio
  completo (espera de borda + liquidacao), mesmo com evidencia
  valida do mesmo commit ja gerada na maquina. Campo build 604:
  migracao de 36 min ate o motor operar.
- Correcao: instalador nao sobrescreve `evidence\` existente
  (`onlyifdoesntexist`; instalacao nova recebe o placeholder) e o
  bootstrap restaura a copia arquivada quando ela passa na mesma
  pre-checagem para o commit instalado ou o equivalente versionado
  (motor/estrategia inalterados), sem apagar o arquivo. Sem copia
  valida, o ensaio completo segue como antes; o gate profundo do
  launcher (account_ref + reexecucao) nao muda. Trial curto para
  commit novo sem equivalencia segue em aberto.
- Status: corrigido em codigo + testes; prova em campo no proximo
  instalador (reinstall do mesmo build sem migracao, painel com
  votos/candles de imediato).
- Commit: branch fix/bug20-evidencia-reuso

## 21. Votacao nao cabia na janela do candle (decisao acima de 60s)

- Print: votos oscilando e decisao terminando depois da janela util
  da borda; par seguinte sem orcamento.
- Causa provada no codigo: timeout de 25s por agente nas 3 fases
  sequenciais (especialistas, sintese, favor/contra) = pior caso de
  75s. O orcamento por fase era so gate de inicio (fase que cabia no
  papel rodava ate o timeout cheio do agente, mesmo com budget de
  15s), so valia no universo completo, o continuo nao tinha teto e a
  onda paralela de pares nao tinha timeout por par.
- Correcao: timeout curto de 12s por agente (estouro = ABSTAIN
  `collect_timeout`, presenca sem voto direcional, nunca trava);
  orcamento duro cumulativo por fase no orquestrador
  (especialistas 18s + sintese 12s + favor/contra 12s = 42s de
  coleta no pior caso, stagger incluido), com o restante da fase
  capando qualquer timeout/override de env e fase vencida registrando
  ABSTAIN sem chamar o agente; teto de coleta de 50s e marco E-5s da
  borda, o que vier primeiro (decisao < 60s); continuo com o mesmo
  teto; onda paralela com timeout por par ate E-5s (max 55s).
  Gate de inicio da fase = o proprio budget duro (18/12/12): gate
  estimado legado maior (25/15/15) pulava fase viavel no meio da
  janela e esvaziava a coleta (missing em tudo, sem coleta_span);
  fase dependente pulada pelo deadline no meio da coleta e prazo
  global explicito (collection_deadline_missed), nao no_quorum.
- Status: corrigido em codigo + testes
  (tests/test_bugs21_23_votacao_banco_trial.py); prova em campo no
  proximo instalador (coleta <= 42s, decisao < 60s, ABSTAIN no log
  quando agente estourar).
- Commit: branch fix/votacao-cabe-janela-banco-sujo

## 22. banco_sujo pos-trial nao limpava sozinho

- Print: trial morre no gate de relancamento com `banco_sujo` e pede
  revisao manual mesmo sem ordem nenhuma.
- Causa provada no codigo: o audit-empty do checker contava QUALQUER
  decisao aprovada como sujeira, inclusive aprovada DEMO recusada a
  jusante (payout abaixo do piso, direcao oposta, gate de limite/
  HALT) sem ordem e sem intent pendente. A tentativa sem sinal nao
  relancava e o ensaio de evidencia parava.
- Correcao: aprovada DEMO recusada sem ordem nao suja - conta DEMO,
  nenhuma ordem ligada, intent ligado so `resolved_no_buy` sem
  contrato. Conta REAL, ordem, intent pendente/desconhecido ou com
  contrato seguem sujando (fail-closed, revisao manual). Nada e
  apagado nem reescrito no banco: o audit reconhece o estado
  terminal real e o relancamento segue sozinho.
- Status: corrigido em codigo + testes
  (tests/test_bugs21_23_votacao_banco_trial.py); prova em campo no
  proximo instalador (trial relanca apos tentativa com aprovada
  recusada sem ordem).
- Commit: branch fix/votacao-cabe-janela-banco-sujo

## 23. Trial de evidencia longo no update (commit novo)

- Print: apos update com commit novo sem equivalencia, dezenas de
  minutos ate o motor operar enquanto o ensaio DRY roda.
- Causa provada no codigo: o gerador de evidencia nao semeava o
  cache do estudo base M15 que a producao ja tinha calculado no dia;
  o trial recalculava do zero dentro da janela da borda, somando ao
  tempo de espera da proxima borda real e as tentativas sem sinal
  (bugs 21 e 22 alongavam cada tentativa e matavam o relancamento).
- Correcao: trial curto viavel sem dado sintetico - o gerador semeia
  o `base-study` fresco da producao (todos os arquivos validos e da
  data de hoje UTC) via `-SeedBaseStudyDir`; cache velho/misto/
  ilegivel nao semeia e nao aborta (trial recalcula como antes).
  Somado a votacao < 60s (bug 21) e ao relancamento sem banco_sujo
  (bug 22), o ensaio tende a fechar na primeira borda. Piso honesto:
  a espera ate a proxima borda M15 real nao encurta (nada sintetico);
  equivalencia de evidencia do bug 20 segue valendo para mesmo
  commit/equivalente.
- Status: corrigido em codigo + testes
  (tests/test_bugs21_23_votacao_banco_trial.py); prova em campo no
  proximo instalador (tempo do trial em commit novo).
- Commit: branch fix/votacao-cabe-janela-banco-sujo

## 24. Ciclo acima de 40s do fechamento do candle

- Causa provada no codigo: apos o bug 21 a coleta ainda podia levar
  42s (18+12+12) com teto de 50s e timeout de agente/HTTP de 12s;
  decisao < 60s, mas ciclo > 40s.
- Correcao: deadline duro de 40s da ancora do candle confirmado ate
  a decisao: coleta <= 32s (especialistas 14 + sintese 9 +
  favor/contra 9, agentes em paralelo, stagger incluido) + reserva
  de 8s para selecao/dispatch; timeout de agente e HTTP de 8s
  (estouro = ABSTAIN collect_timeout, presenca sem voto); deadline
  ancorado no candle, nao no inicio tardio da coleta; onda paralela
  com teto de 40s por par; continuo com o mesmo teto; quorum dos
  disponiveis (5 direcionais no perfil + ABSTAIN presenca);
  analyst_news na cadeia free rapida existente (gpt-oss-20b ->
  120b -> flash-lite -> lightning, chaves existentes, sem chave
  nova). Gate de fase do bug 21 e fallback sem_voto intactos.
- Replay pre-instalador: scripts/replay_ciclo40s.py le o cycle-log
  real e reporta n/p50/p95/max e ciclos acima de 40s (rc 3 =
  estourou, nao instalar; rc 2 = sem dado mensuravel). Sem log real
  nao ha numero: nada sintetico.
- Status: corrigido em codigo + testes
  (tests/test_ciclo40s_deadline.py); prova em campo = replay do
  cycle-log DEMO antes do instalador (p95 <= 40s, zero acima).
- Commit: branch fix/ciclo-40s-deadline

## 25. Ciclo de 105s com deadline de 40s (bug 24 nao era global)

- Causa provada no codigo: o deadline do bug 24 so cobria a coleta
  a partir de uma ancora tardia (fim do prep). Fora dele somavam:
  prep/candle fetch sequencial (atlas, H1, estudo, azathoth, role,
  calendario, stooq, memoria, cada um com teto proprio), ondas de
  votacao em serie (cada onda com teto novo de 40s), espera do
  candle por poll de snapshot, cotacao da reserva em serie por
  ranking, role inputs do continuo sem teto, gate dos disponiveis
  existente no orquestrador mas nunca ligado pelo runner e
  asyncio.wait_for esperando agente que ignora cancelamento
  (shield/retry/sync) em vez de abandonar.
- Correcao: deadline GLOBAL de 40s (prep+coleta+decisao, marco E-5s
  segue valendo) que cancela os pendentes e decide com quem fechou
  (quorum dos disponiveis/fallback); onda UNICA de votacao e
  pre-coleta com concorrencia (coleta 8, votacao 6) + rate de
  arranque por par; candle fetch antes e em paralelo (atlas com a
  pre-coleta; H1/estudo/azathoth/role juntos; calendario/stooq/
  memoria juntos); candle pelo evento do ultimo fechado do feed
  assinado (epoch + rx utc/mono), sem poll nem fetch no ciclo;
  cancelamento DURO de agente (estouro = ABSTAIN collect_timeout,
  inclusive fila do semaforo), prep/cache, cotacao e evidencia
  (bind lento descarta, fail-closed, sem intent); reserva com
  cotacoes em paralelo por ranking e timeout duro por cotacao
  (reserva local e dispatch seguem seriais na ordem do ranking);
  profiling com timestamps por etapa (inicio/fim utc, duracao,
  restante do deadline, duracao/motivo por agente) no cycle-log.
- Replay: scripts/replay_ciclo40s.py aceita varios cycle-logs
  historicos e reporta p50/p95/max por etapa do pipeline, etapa
  gargalo e meta zero ciclos acima de 40s (rc 3 = estourou, nao
  instalar; rc 2 = sem dado real). Nada sintetico.
- Status: corrigido em codigo + testes
  (tests/test_bug25_ciclo_deadline_global.py); prova em campo =
  replay do cycle-log DEMO antes do instalador (p95 <= 40s, zero
  acima) e profiling_etapas mostrando a etapa gargalo.
- Correcao de rota na revisao da CI: o gate dos disponiveis NAO
  liga no runner. Fase sem fatia pro budget nao abre no corte de
  40s, registra sem quorum e o fallback sem_voto segue como rede;
  abrir com qualquer fatia deixava voto parcial numerico fingir
  quorum e o no_quorum_sem_voto nunca registrava (voto faltando
  nunca conta como completo). Pre-coleta segue sob o deadline
  global de 40s (marco E-8s no teto por par e no timer), contexto
  neutro completo (events vazio fecha no Tokei, sem KeyError) e
  fase pulada com zero votos disponiveis nao vira
  collection_deadline_missed.
- Commit: branch fix/ciclo25-onda-unica-deadline40

## 26. Provedores falhando sem distribuir agentes pelas chaves saudaveis

- Campo DEMO (main 2e9352e, 1h): groq 71 tentativas barradas pelo
  medidor local de cota (tpm/tpd, latencia 0) e 4 ok; gemini 28 erros
  HTTP (429) e 24 ok; openrouter 8 skip
  OpenRouterContextUnavailable; nvidia 33 ok em 33. O fallback existia
  dentro da chamada, mas a chamada seguinte voltava a comecar pelo
  provedor falho (sintese/contra no gemini 429, debate/news no groq
  sem cota), gastando a janela do ciclo.
- Correcao: saude por provedor no failover - falha recente (429
  esgotado, cota do medidor, skip, 401/403, rede/timeout) rebaixa o
  provedor inteiro por 60s (300s em 401/403) nas proximas chamadas,
  distribuindo os agentes pelas chaves EXISTENTES saudaveis; nenhuma
  chave nova, nenhuma rota criada, cadeia explicita do papel
  (ModelPolicy/news) continua mandando na ordem.
- Status: corrigido em codigo + testes
  (tests/test_bugs26_27_provedores_tokei_demo.py); prova em campo no
  proximo instalador (llm_routes sem repetir provedor falho na
  chamada seguinte).
- Commit: branch fix/provedores-tokei-demo-aviso

## 27. Tokei bloqueia DEMO por calendario sem cobertura da moeda

- Campo DEMO: analise_continua_tokei repetido so em frxUSDMXN e
  frxUSDPLN. Causa provada no codigo: MXN/PLN nao estao nas moedas
  validas do calendario FF, high_impact_window devolve None e o guard
  fecha em calendar_unknown para sempre nesses pares (calendario
  indisponivel/stale fecha igual).
- Correcao: calendar_unknown/calendars_unavailable em DEMO vira aviso
  visivel (aviso_calendario no guard, reason_code mantido), sem
  bloqueio, na coleta, no refresh pos-analise e no binder de
  evidencia/reserva/dispatch (conta derivada do environment do
  scope). Em REAL e conta ausente/desconhecida o bloqueio se mantem
  (fail-closed). Noticia High conhecida, mercado fechado/
  desconhecido e gates oficial/volatilidade seguem bloqueando nas
  duas contas.
- Status: corrigido em codigo + testes
  (tests/test_bugs26_27_provedores_tokei_demo.py); prova em campo no
  proximo instalador (USDMXN/USDPLN coletando em DEMO com aviso).
- Commit: branch fix/provedores-tokei-demo-aviso

## 28. Painel divergente do ciclo (par sem linha e tempos ausentes)

- Campo DEMO: painel no par padrao sem linha na onda mostrava
  unavailable/idade 0 com o motor operando em outros pares, e os
  tempos de coleta/etapas do deadline nao apareciam no endpoint.
- Correcao: read_continuo_status publica ultimo_simbolo e
  ultimo_ciclo_age_s do ultimo ciclo real (sem atribuir voto de outro
  par) e timing_etapas_s numericos + deadline_estourado da mesma
  linha escolhida.
- Status: corrigido em codigo + testes
  (tests/test_bug28_painel_ciclo_tempos.py); prova em campo no
  proximo instalador.
- Commit: branch fix/painel-ciclo-tempos

## 29. Borda de 103s fora do pipeline de 40s (onda e dispatch)

- Campo DEMO: episodio da borda 103,4s - ranking serial ~14s,
  pre-coleta 4,6s, onda unica 40,3s com concorrencia 6 (12 de 25
  coletados, 13 vote_collection_failed), consumo serial ~8s e
  espera do dispatch ate a grade ~36s; candle idade 82,5s no
  dispatch. O deadline de 40s so cobria a onda, nao o episodio.
- Correcao (borda-40, so multi+universo; legado serial intacto):
  janela abre em E-40 com candle alvo E-90 (tolerancia de 1 candle,
  nunca antes do fechamento provado), ranking dos 25 em paralelo,
  pre-coleta dos 25 de uma vez, onda com concorrencia 13, deadline
  de coleta ancorado no inicio do episodio (T+28s, reserva 12s para
  consumo+dispatch) e dispatch alinhado na grade com fases/guardas
  de proposal/intent intactas (meta janela->dispatch <=40s).
  Painel publica tempos do ultimo ciclo real
  mesmo sem linha do par pedido.
- Status: corrigido em codigo + testes
  (tests/test_bug29_borda40_onda25.py); prova em campo = 3 bordas
  DEMO com ciclo total <=40s, votos/quorum e painel conferidos.
- Commit: branch fix/borda40-onda25-dispatch-imediato

## 30. Timer E-12 cancela o consumo da borda-40 e painel unavailable sem motivo

- Campo DEMO (main do bug 29): bordas do ensaio DRY com coleta
  dos 25 fechando dentro do deadline, mas pipe cancelado,
  zero votos/decisoes no banco, fallback_sem_orcamento e
  e8_sem_sinal; evidencia nao fechava, motor nao subia e o
  painel ficava unavailable/sem_dado com idade do ultimo
  ciclo crescendo.
- Causa provada no codigo: janela E-40 + deadline de coleta
  T+28s cai exatamente em E-12, o mesmo teto do timer de
  fallback; o cancelamento vencia a corrida contra o fim da
  onda e o consumo/dispatch dos votos ja coletados nunca
  comecava. A flag de fase de consumo so ligava depois da
  onda voltar, tarde demais.
- Correcao: fase de consumo liga na abertura da onda dos 25
  e ai o teto do timer na borda-40 vira
  E-2 (consumo/dispatch pelas guardas da grade); sem voto
  onda, teto E-12/E-8 segue cancelando pipeline lento e
  o fallback fica intacto. Legado serial intacto. Painel continuo publica
  migracao_evidencia (status/rc/idade, etapa do trial,
  bordas tentadas, teto/falta da tentativa, proxima borda e
  idade do ultimo sinal) e estado_robo=migrando_evidencia
  enquanto a prova da versao atual gera, ou migracao_parada
  se ficar mais de 5 min sem sinal, sem inventar voto nem
  esconder HALT/pausa.
- Status: corrigido em codigo + testes
  (tests/test_bug30_timer_consumo_painel_migracao.py); prova
  em campo = 3 bordas DEMO com votos/quorum/ordens contados,
  tempos por agente e painel conferidos, instalacao limpa e
  por cima antes de qualquer release.
- Commit: branch fix/borda40-timer-consumo-painel-migracao

## 31. Voto coletado na onda nao ia ao banco sem dispatch

- Campo DEMO (main do bug 30): borda com coleta dos pares
  elegiveis e votos dos 11 no cycle-log, mas banco do trial
  com zero votos/decisoes/ordens: sem quorum (4 direcionais,
  limiar 5 da regra 5de8; presenca/ESPERAR nao conta direcao)
  e com o pipe cancelado no consumo, nada gravava. Voto so
  persistia no dispatch ou no painel persistido opt-in.
- Causa provada no codigo: callback da onda so guardava o
  estado em memoria; _persist_decision (dispatch) e
  _persist_panel_cycle (flag opt-in) eram os unicos caminhos
  de INSERT em votes do runner.
- Correcao: callback da onda (e o caminho sequencial antes do
  consumo) grava signal+votos sem decision via fila writer
  unica shielded, com commit na transacao; cancelar o pipe
  nao cancela o writer nem o item enfileirado. Idempotente
  por par/borda, abstencao marcada com o motivo real, signal
  sem decision nao bloqueia dispatch, nao suja o audit-empty
  do trial e nao vira operacao no scoreboard. Falha de
  gravacao registra voto_persist_falhou sem derrubar a onda.
- Status: corrigido em codigo + testes
  (tests/test_bug31_voto_callback_banco.py, inclui cancelar o
  pipe e ler os votos de outra conexao); prova em campo =
  reinstalar limpa e por cima e 3 bordas DEMO com votos no
  banco contados sem IDs, tempos, quorum, ordem e painel,
  antes de qualquer release.
- Commit: branch fix/voto-callback-banco

## 32. Ordem abaixo do quorum de 5 direcionais via fallback forcado

- Campo DEMO (main do bug 31): borda com 4 direcionais
  (CALL4/ESPERAR6) despachou ordem DEMO pela entrada forcada e
  borda com 1 direcional aprovou FALLBACK_FORCADO. ESPERAR e
  presenca, nunca direcao; o toggle sem_entradas_forcadas estava
  desligado de fabrica e gravado desligado no config do campo.
- Mitigacao imediata no campo: toggle ligado no config-local
  (backup local preservado, sem restart; runner rele a cada
  ciclo), DEMO sempre, sem HALT.
- Correcao (PR 1, so quorum): selecao forex exige 5 votos
  direcionais (CALL/PUT disponiveis com conf>0) como regra
  unica, sem opt-in por env; padrao de fabrica do toggle ligado;
  runner forca sem_entradas_forcadas no ciclo e no fallback,
  toggle antigo gravado nao religa ordem. Abaixo de 5:
  NO_TRADE_QUORUM/sombra medida, zero ordens. Corte de ciclo
  fica para PR separada.
- Status: corrigido em codigo + testes
  (tests/test_bug32_quorum5_sem_fallback.py, 0 ordens abaixo
  de 5 e piso exato em 5); prova em campo = instalar limpa e
  por cima e 3 bordas DEMO com votos/quorum/ordem contados sem
  IDs antes de qualquer release.
- Commit: branch fix/quorum5-sem-fallback

## 33. Corte de 35s, relogio Deriv no painel e settle background com limite

- Campo DEMO: dispatch nas bordas com ordem em ~40s de ciclo e
  restam_borda negativo; relogio Deriv existia atras de flag e o
  launcher de producao nao ligava; painel sem corte/offset.
- Correcao: deadline do ciclo 35s, janela E-35, coleta T+28,
  consumo/dispatch 7s; launcher
  passa --clock-sync (bordas no relogio do servidor, offset
  logado); cycle-log e painel publicam corte_ciclo_s,
  quorum_limiar_dir, quorum_dir e relogio_deriv_offset_s.
- Settle background: limite de espera apos o deadline do episodio de
  vencimento + 35s (junto do corte); estourou, registra
  settle_background_pendente e o drain do proximo boot grava o
  resultado. Settle concluido grava settle_resultado com
  borda_epoch, settled_at_epoch, result e settle_profit, sem
  IDs.
- Status: corrigido em codigo + testes
  (tests/test_bug33_corte35_settle.py); prova em campo =
  instalar limpa e por cima e 3 bordas DEMO com tempos, votos,
  quorum, ordem, settle e painel contados sem IDs antes de
  qualquer release.
- Commit: branch fix/corte35-settle-background

## 34. Instalador terminava sem relancar o app (painel fora do ar)

- Campo DEMO: update por cima parou a pilha antiga para trocar o
  payload, setup saiu rc=0 e o painel ficou fora do ar (sem
  listener na 3100) ate reabertura manual. Nao era crash do build
  novo: faltava o relancamento pos-instalacao.
- Correcao: no ssPostInstall o setup roda
  omni-reabrir-pos-instalacao.ps1, que sobe a bandeja instalada e
  espera /health 200 por ate 60s; sem resposta, o setup falha
  (RaiseException) em vez de declarar sucesso. Windows dry confere
  o painel de pe ao fim do setup sem subir nada na mao e para a
  pilha para as sondas seguintes.
- Status: corrigido em codigo + testes
  (tests/test_bug34_instalador_relanca_app.py); prova em campo =
  instalar limpa e por cima com painel respondendo ao fim do
  setup, antes de qualquer release.
- Commit: branch fix/installer-relaunch

## 35. Voto que perde o prazo nao gravava e janela E-35 deslocava a coleta

- Campo DEMO: borda com votos no log e banco do trial zerado;
  pares com voto cairam em collection_deadline_missed antes do
  callback da onda gravar. A janela em E-35 empurrava a ancora
  da coleta e o prazo estourava.
- Correcao: janela volta a abrir em E-40 no relogio Deriv
  (coleta T+28=E-12, consumo/decisao 7s ate E-5 = corte de
  35s do inicio, dispatch alinhado na grade). Voto que chegou
  e perdeu o prazo grava sempre via fila writer shielded como
  late=1, approve=0, abstain_reason='late' (direcao no
  rationale), sem decision: nunca conta quorum/ordem.
  Migracao v5 adiciona votes.late.
- Status: corrigido em codigo + testes
  (tests/test_bug35_voto_late_borda40.py, borda simulada com
  decisao em 35s e late gravado mesmo com pipe cancelado);
  prova em campo = instalar por cima e medir borda DEMO com
  votos no banco, tempos e quorum contados sem IDs.
- Commit: branch fix/voto-late-borda40

## 36. Migracao refem de quorum para aceitar evidencia DRY

- Campo DEMO: trial com votos gravados e decisao correta de nao
  operar sem quorum terminava no_signal_documented, mas a evidencia
  so era emitida com dispatch validado; a bandeja repetia o ensaio
  e a producao nao voltava em mercado lateral.
- Correcao: SEM_SINAL_NA_JANELA emite manifesto
  dry_no_signal_ok somente com votos gravados no banco do trial,
  zero ordens/intents pendentes/outbox e checker inconclusivo
  auditado; a validacao reexecuta o post-dry no zip e confere a
  contagem de votos. Sem votos, segue reprovado. Quorum e regra de
  ordem nao mudam.
- Status: corrigido em codigo + testes
  (tests/test_ensaio1_checker.py,
  tests/test_bug20_evidencia_reuso.py,
  tests/test_bug7_evidencia_dry_instalado.py); prova em campo =
  instalar por cima, migracao fechar na primeira borda com votos e
  continuo live conferido, so DEMO.
- Commit: branch fix/migracao-fecha-evidencia

## 37. Migracao relanca trial sem sinal por ate 2h

- Campo DEMO: mesmo com a evidencia sem sinal aceita (bug 36), o
  controlador relancava o trial a cada janela no_signal_documented
  (MaxAttempts=24, teto de etapa 7200s): a tentativa 1 fechou com
  votos gravados e a tentativa 2 comecou em seguida, segurando a
  producao.
- Correcao: parametro -MaxAttempts no controlador (padrao 24,
  ensaio manual intacto); o gerador da migracao instalada passa
  -MaxAttempts 1, entao a primeira janela sem sinal com votos
  emite SEM_SINAL_NA_JANELA e a migracao fecha.
- Status: corrigido em codigo + testes
  (tests/test_bug7_evidencia_dry_instalado.py); prova em campo =
  instalar por cima e migracao fechar apos uma tentativa, so DEMO.
- Commit: branch fix/migracao-uma-tentativa

## 38. Continuo sem amostra por horas sem alerta do supervisor

- Campo DEMO: producao parou na instalacao/migracao e nunca voltou:
  rc 8 (no_signal_documented) era saida limpa e o supervisor abria
  outra janela ate o deadline de 7200s, sem entregar
  SEM_SINAL_NA_JANELA ao gerador; cada instalacao reiniciava o ciclo.
  Endpoint com amostra antiga por horas, sem alerta explicito.
- Correcao: migracao pede UMA janela limpa (MaxJanelasLimpas=1,
  deadline 2100s): no_signal com votos e terminal e a evidencia
  fecha na primeira janela. Endpoint publica
  amostra_parada_maior_5min; bandeja avisa
  (balao + log, no maximo 1x/30 min, respeitando STOP do dono) com
  motor vivo ou migracao em curso, sem matar o motor; retry de
  migracao com backoff exponencial de 1 a 30 min e timeout de 35 min
  encerrando so a arvore DRY travada antes do retry.
- Status: corrigido em codigo + testes
  (tests/test_bug37_supervisor_continuo.py); prova em campo =
  instalar por cima e conferir alerta/endpoint e volta do continuo
  live, so DEMO.
- Commit: branch fix/supervisor-continuo-alerta

## 39. Update por cima reinicia migracao de evidencia em andamento

- Campo DEMO: atualizar o app durante a migracao de evidencia
  matava o gerador/controlador e o boot seguinte comecava outra
  janela cheia de ensaio, mesmo com bordas e votos ja coletados;
  updates em sequencia seguravam a producao por horas. Afeta o
  usuario final da mesma forma.
- Correcao: checkpoint duravel em work/migracao-evidencia.json
  (inicio, prazo e pasta do ensaio). Update/restart retoma com o
  tempo decorrido creditado, reusando a pasta do ensaio e rodando
  so o restante ate a proxima borda valida no codigo novo; voto
  de commit antigo nao vira evidencia do novo. Checkpoint velho,
  ilegivel ou encerrado nao encurta a prova. Painel mantem
  idade/prazo do inicio original.
- Status: corrigido em codigo + testes
  (tests/test_bug39_migracao_retoma_update.py); prova em campo =
  update por cima durante a migracao, retomada conferida e
  continuo live com amostra nova, so DEMO.
- Commit: branch fix/migracao-retoma-update

## 40. Endpoint padrao do continuo ancorava num par fixo

- Campo DEMO: `/api/continuo/status` sem symbol forcava um par
  fixo; sem linha desse par na cauda do cycle-log, respondia
  unavailable/live=false mesmo com ciclo novo, votos e ESPERAR
  observado de outro par. Com symbol explicito do ciclo, o mesmo
  endpoint respondia observed/live=true.
- Correcao: sem symbol, ancora no ultimo ciclo com votos reais
  (cycle-log ou export da mesma borda) e publica
  symbol_padrao_ultimo_ciclo=true; corte/quorum/offset vem da
  mesma linha dos votos. Symbol explicito nunca e trocado e
  simbolo invalido segue recusado.
- Status: corrigido em codigo + testes
  (tests/test_parciais_bugs8_14_setup.py); prova em campo =
  instalar por cima apos a janela de medicao e conferir endpoint
  padrao live com agentes batendo com o log, so DEMO.
- Commit: branch fix/continuo-padrao-ultimo-ciclo

## 41. Item 31: RAM da pilha acima da meta por stack pesada no motor

- Campo DEMO: medicao de 1h com 360 amostras deu RAM media da soma
  dos processos acima de 300 MB e pico maior; o motor era o maior
  processo. A causa principal era pandas/pandas_ta/numba residente
  para indicadores, estudo de grafico, estudo de base e prewarm.
- Correcao: formulas equivalentes em Python puro, preservando
  inicializacao, NaNs e valores numericos; prewarm aquece somente
  fusos e indicadores puros. Teste em subprocesso prova que
  pandas, pandas_ta e numba nao entram no processo do motor.
- Status: corrigido em codigo + testes
  (tests/test_item31_ram_indicadores_puros.py); prova em campo =
  instalar por cima, nova janela limpa de 1h sem mexer na maquina,
  media abaixo de 250 MB, so DEMO.
- Commit: branch fix/item31-ram

## 42. Bug 9: quorum do painel com denominador divergente do log

- Campo DEMO: borda de producao com backend e endpoint batendo
  agente a agente, mas o cartao de consenso mostrava quorum X/8
  (total de votantes) enquanto o cycle-log registrava quorum_dir
  X/5 (limiar minimo de votos direcionais). O diario ao vivo da
  engrenagem repetia o /8.
- Correcao: painel e diario mostram X/5, o mesmo denominador do
  backend; tooltip declara o limiar minimo de 5 direcionais.
- Status: corrigido em codigo + teste
  (tests/test_bugs8_9_13_14.py); prova em campo = borda de
  producao com print do painel batendo com o log, so DEMO.
- Commit: branch fix/bug9-quorum-painel-5

- Complemento bug 9: o numerador tambem divergia (painel recontava
  so agentes role=vote; backend conta direcionais disponiveis dos
  11, incluindo gate/modificador). Correcao: relay publica
  agentes_quorum_dir da mesma linha dos votos e o painel usa esse
  numero, com fallback de recontagem so em build antigo sem o campo.

## 43. Release nova com versao antiga no instalador

- Campo DEMO: release publicada com asset e VERSION internos de
  versao anterior, embora o COMMIT fosse o da release. O updater
  compara VERSION, entao o app nao reconhecia a propria versao.
- Causa provada no workflow: inputs legados de release unica
  junto de manifest/config faziam o release-please ignorar o
  extra-files generico que sincroniza MyAppVersion no .iss.
- Correcao: workflow passa so manifest/config/token; MyAppVersion
  alinhado ao manifest; teste afirma igualdade manifest x .iss e
  ausencia dos inputs legados.
- Status: corrigido em codigo + teste
  (tests/test_versao_build_pacote7.py); prova em campo = proxima
  release com asset/VERSION/rodape na versao da tag, limpa e por
  cima, so DEMO.
- Commit: branch fix/release-versao-instalador

- Complemento bug 9 (continuo local): a linha mais nova do par
  pode ser resumo sem votes/quorum_dir, com votos vindos do
  export da mesma borda; o endpoint continuo nao publicava
  quorum_dir e o painel local caia na recontagem parcial.
  Correcao: continuo publica o quorum_dir da linha de votos da
  mesma borda/par. Prova em campo = print do painel com
  numerador igual ao cycle-log, so DEMO.

- Complemento bug 9 (par automatico): sem par salvo na engrenagem,
  o painel forcava o simbolo inicial explicito na query; se a borda
  ancorada pelo backend era outro par, o endpoint devolvia base sem
  linha e o cartao zerava mesmo com quorum_dir positivo no log.
  Correcao: sem escolha salva, painel pede o status sem symbol,
  aceita o par ancorado e exibe esse par; escolha salva continua
  explicita e nunca e trocada. Prova em campo = borda de producao
  com print do painel e cycle-log no mesmo par/numerador, so DEMO.
