# Bugs v1.1.0

Registro numerado dos bugs observados na instalacao v1.1.0 (update
preservando dados, modo DEMO). Prints referenciados de forma generica,
sem dados sensiveis. Atualizar status e commit a cada correcao.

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
  fechamento do bug 7 (motor DEMO operando no instalador). Revisao
  segura do HALT na interface segue aberta.
- Commit: - (reconciliacao em campo, sem commit)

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
  setup para usuario antigo segue aberta.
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
  PR #599 (commit anotar apos squash).
- Commit: a592e0a (setup/build) + PR #599 (gerador/checker)

## 10. Grafico mistura candles com gap de horas/dias

- Print: serie M15 descontinua no grafico, velas de horas/dias atras
  coladas nas novas como se fosse serie continua.
- Causa provada no codigo: o launcher publicava as ultimas 60 velas
  do banco sem olhar o epoch e o grafico espacava por indice (rotulo
  so HH:MM), entao gap de motor parado/fim de semana sumia.
- Correcao: so o ultimo trecho contiguo M15 (diff de epoch == 900)
  sai do launcher, do validador do relay e do adaptador web; vela
  velha nunca mistura com a nova. Nenhuma vela e sintetizada.
- Status: corrigido na branch fix/bugs10-11, com testes; prova em
  campo no proximo instalador.
- Commit: - (anotar apos squash)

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
- Status: corrigido na branch fix/bugs10-11, com testes; prova em
  campo no proximo instalador.
- Commit: - (anotar apos squash)
