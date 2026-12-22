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
- Status: aberto, diagnostico fechado; falta ler motivo/detalhe/ts do
  arquivo de HALT na maquina para distinguir HALT antigo de novo e
  implementar revisao segura na interface.
- Commit: -

## 2. Banner de primeira vez e conexoes apos update

- Print: banner pedindo assistente de configuracao, backup aguardando
  e Drive nao conectado, mesmo apos update preservando dados.
- Causa provada no codigo: o banner aparece quando a configuracao nao
  consta concluida e as etapas obrigatorias nao constam provadas;
  gravar token e chaves nao marca as etapas, entao usuario antigo
  reve o banner. O marcador de Drive conectado nunca era gravado apos
  a autorizacao, entao o rodape dizia nao conectado para sempre.
- Status: marcador do Drive corrigido nesta branch; banner para
  usuario antigo segue aberto (migracao de setup com prova real).
- Commit: ca66de1 (marcador do Drive)

## 3. Engrenagem abre 404 sem voltar

- Print: clique na engrenagem de configuracoes abre pagina 404, sem
  caminho de volta visivel.
- Causa provada: os links apontam para `/config`, mas o export
  estatico gera `config.html` e o servidor estatico nao resolvia a
  rota sem extensao. `/config.html` sempre funcionou.
- Correcao: servidor estatico resolve rota sem extensao para o
  arquivo `.html` ou `index.html` correspondente do export, mantendo
  404 honesto para rota inexistente. Teste de regressao incluido.
- Status: corrigido nesta branch, aguardando CI e merge.
- Commit: ca66de1
- Contorno imediato: Alt+seta esquerda volta ao painel; fechar e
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
- Status: corrigido nesta branch, aguardando CI e merge. Vale no
  proximo instalador; na maquina atual, limpar o cache de icones do
  Windows ou reinstalar por cima com o instalador novo resolve.
- Commit: ver historico da branch fix/painel-config-404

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
- Status: corrigido nesta branch, aguardando CI e merge.
- Contorno imediato: abrir o endereco terminando em `/config.html`
  na barra do navegador do painel.
- Commit: ca66de1
