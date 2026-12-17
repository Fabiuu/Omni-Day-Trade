# Roteiro Windows limpo — itens 13 e 34 (aceite final do instalador)

Um único teste, no fim, com o instalador final, num Windows limpo
descartável. Fecha junto: item 13 (parte máquina limpa), item 34
(instalador final) e "instalador pra qualquer PC". FAIL em qualquer
linha = não instala no PC do dono; corrige, rebuilda e repete o
roteiro inteiro.

Pré-condições: DEMO de integração fechada (≥30 liquidadas, votos dos
11 por operação, ciclo noturno registrado) e build final do commit
aprovado da main. Este roteiro não afirma instalador pronto antes
disso. Só DEMO, nada pago, nenhum segredo/PII em evidência: só
agregados sanitizados. Nenhum loginid, nem mascarado, em log,
arquivo ou relatório.

## Ambiente

- Windows Sandbox ou VM descartável no PC de teste, imagem limpa,
  sem Node, sem Python, sem git pré-instalados (conferir e registrar
  as três ausências antes de instalar).
- Sem admin: instalação por usuário, pasta padrão e, numa segunda
  passada, pasta não-padrão escolhida na tela do instalador.
- Rede ligada só para feed/painel; nenhuma porta aberta no roteador.

## Passo 0 — hash do setup

- Conferir SHA-256 do `OmniDayTrade-Setup-<versao>.exe` contra o hash
  publicado junto do commit; registrar hash + commit na evidência.
- Divergiu: FAIL, parar, não executar.

## Passo 1 — instalação limpa

- Executar o setup sem admin, concluir na pasta padrão.
- Abrir o app: painel abre, nasce em DEMO, versão no rodapé confere
  com o pacote, assistente de primeira vez visível sem login prévio.
- Repetir em pasta não-padrão (VM nova ou desinstalar antes): mesmo
  resultado, sem caminho fixo quebrado.

## Passo 2 — token só DEMO, pelo dono

- O dono cola o token DEMO na tela de primeira configuração; ele vai
  pro cofre do Windows (Credential Manager), nunca pra arquivo do
  pacote, log ou evidência.
- Prova de DEMO: tipo de conta virtual na API (`is_virtual=1`) +
  autenticação DEMO do WebSocket. Prefixo de loginid não é prova e
  loginid nenhum é registrado, nem mascarado. Sem as duas provas:
  FAIL, parar, nenhuma ordem.

## Passo 3 — aceite funcional completo

- Rodar os 5 testes de `docs/ROTEIRO_ACEITE_FINAL_5_TESTES.md` na
  build instalada (trade com 11 papéis, trava de notícia, queda de
  rede, fechar/reabrir com memória, soak).
- Perfil de fábrica conferido contra a tabela abaixo: tudo ligado,
  exceto os 2 toggles registrados desligados.
- Análise contínua dos 25 pares, empilhar mesma direção no mesmo par
  permitido, direção oposta no mesmo par bloqueada, sem teto global
  nem por par; proteções configuradas (stake, limites, HALT) valem.

## Passo 4 — p95 do item 13 (definição operacional)

- Rota medida: latência residual de borda do ciclo de decisão
  (harness do item 13 em main), máquina limpa, sem outra carga.
- Warm-up: descartar as 3 primeiras amostras de cada série.
- Amostras: 2 séries (normal e inversa), 10 amostras válidas por
  série depois do warm-up; amostra inválida é descartada e reposta,
  nunca contada como zero.
- Critério: p95 ≤ 300 ms nas duas séries; variação entre séries
  registrada.
- Evidência: JSON sanitizado só com agregados (n, p50, p95, máximo,
  variação, commit, hash do setup) — sem hostname, sem loginid, sem
  contract_id, sem caminho com nome de usuário.

## Passo 5 — checklist REAL sem dinheiro real

Nenhuma ordem REAL neste teste; só comportamento de modo:

- [ ] Troca DEMO→REAL em um clique do dono, sem confirmação; e
      REAL→DEMO idem. Agente nunca clica.
- [ ] App abre no último modo usado.
- [ ] Restart volta no último modo com alerta "reiniciou" visível
      (obrigatório se REAL).
- [ ] Modo persistido ausente ou corrompido abre em DEMO
      (fail-safe), nunca em REAL.
- [ ] Nunca troca de modo sozinho (boot, update, reconexão, erro).
- [ ] Proteções configuradas valem em REAL (stake, limites de
      perda, HALT) — conferidas na tela/config, sem enviar ordem.

## Passo 6 — update A→B preservando dados

- Com a versão A instalada e dados gerados (config, journal,
  memória, toggles), aplicar o update 1-clique pra versão B.
- Conferir: configuração, journal, memória e toggles intactos;
  migração sem perda; painel abre em DEMO/último modo; versão nova
  no rodapé. Rollback disponível se o update falhar no meio.

## Passo 7 — desinstalação sem resíduo

- Desinstalar pelo Windows; conferir: nenhum processo, nenhuma porta
  escutando, nenhuma tarefa agendada, pasta do app removida.
- Dados do usuário só somem se o desinstalador perguntar e o dono
  confirmar; cofre só é limpo por ação explícita do dono.

## Perfil de fábrica (tabela verificável)

Fonte: `_PERFIL_ENV_FIXA` em `scripts/launcher_demo_continuo.py` +
toggles em `engine/api/config_local.py`. Defaults do código seguem
OFF pros testes; o perfil do instalador liga.

| Grupo | Estado de fábrica | Como conferir |
|---|---|---|
| Flags do perfil (`ODT_*` de `_PERFIL_ENV_FIXA`, incl. ciclo noturno, memória consolidada, seletor/gate sombra, warming-up, backup de logs, news boot diag, streak stake item 15, exposição de moeda item 16) | ON (`=1`) | env efetivo do episódio / inventário de flags |
| Peso mínimo de agente | 0,90 em todas as rotas | config do ciclo noturno |
| Toggle "Remover entradas forçadas" (`demo96_sem_entradas_forcadas`) | OFF | `config-local.json` nasce `false` |
| Toggle trava de volatilidade extrema (`demo96_vol_extrema_sombra`, item 21) | OFF | `config-local.json` nasce `false` |
| Stake forex | manual, padrão US$ 1, congelada na sessão | tela de ajustes |
| Limites de perda sessão/dia | DESLIGADO se ausentes | tela de ajustes |

Qualquer flag do perfil ausente/desligada ou toggle nascendo ligado
= FAIL do passo 3.

## PASS/FAIL final

| Linha | PASS exige |
|---|---|
| Ambiente limpo | sem Node/Python/git, sem admin |
| Hash | setup confere com o publicado |
| Instalação | padrão e não-padrão, painel em DEMO |
| Prova DEMO | `is_virtual=1` + auth DEMO do WS, zero loginid |
| Aceite funcional | 5 testes verdes, perfil conforme tabela |
| p95 item 13 | ≤300 ms nas 2 séries, JSON sanitizado |
| REAL sem dinheiro | checklist do passo 5 inteiro |
| Update A→B | dados preservados, rollback ok |
| Desinstalação | sem processo/porta/tarefa/pasta |

Todas PASS: itens 13 e 34 fecham (34/35 → 35/35) e o dono instala
no PC dele. Qualquer FAIL: itens seguem abertos, nada instala no PC
dele, evidência sanitizada guardada com a linha que falhou.
