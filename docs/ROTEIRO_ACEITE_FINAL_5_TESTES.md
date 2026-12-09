# ROTEIRO DE ACEITE FINAL — os 5 testes na build instalada (DEMO)

Base: roteiro mínimo de aceite decidido em 19/11 (critério oficial da versão
final), atualizado para a **build final instalada** (20 melhorias dentro,
painel Next 15.5.28), para a configuração do teste longo DECIDIDA em 08/12
(issue #254) e para os requisitos de 02:40 de 09/12: **cada aceite com
comando, resultado esperado e onde ver o log**. Os 5 testes já passaram na
build antiga (11-21→25/11: 3 e 4 aprovados; 1 aprovado com a ressalva 1b da
Fumi; 2 aprovado simulado com prova live em 25/11; 5 aprovado com meta de
RAM não-bloqueante) — esta é a re-roda **oficial na versão final**.

**Onde roda:** máquina/VM limpa (sem Node global nem nada pré-instalado —
ordem 02:40), NUNCA o PC da recepção (congelado com o motor rodando;
reinstalação nele só no passo final, com tudo pronto e testado).

**Limites invioláveis (todos os testes):** TUDO roda em conta DEMO, sem
exceção — os 5 aceites, do pré-passo ao último (prova: `is_virtual=1`,
USD, conta pareada); stake = a fixa da sessão
(`ODT_FOREX_STAKE_USD`, definida pelo dono); app sobe em DEMO por padrão e
**reaproveita o token Deriv já configurado** no Gerenciador de Credenciais
(nunca pede token novo); REAL NUNCA ligado por agente — só pelo clique do
dono; STOP é dele (painel/sentinela), nunca dos agentes.

## Pré-passo 0 — conferir o tipo de conta (antes do 1º aceite)

- **Comando:** abrir o painel local e ler o selo da conta no topo; sem
  trade ainda, conferir também o modo salvo:
  ```powershell
  Get-Content "$env:USERPROFILE\Documents\OmniDayTrade\work\config-local.json"
  ```
- **Resultado esperado:** selo do painel mostrando **DEMO** e config em
  modo DEMO (conta virtual, `is_virtual=1`). Qualquer evidência de conta
  REAL → **PARAR tudo e não rodar nenhum aceite**; só o dono decide o
  próximo passo.
- **Prova escrita:** registrar o **loginid da conta** no log do aceite
  (painel ou primeiro receipt de `work\evidence\`). Regras duras
  (correção do dono 04:41 09/12):
  (1) a checagem é **exata no começo da string** — o loginid tem de
  COMEÇAR com `VRTC` (conta virtual Deriv); "conter VRTC" no meio não
  vale;
  (2) loginid **vazio, ausente ou ilegível é FALHA → PARAR tudo**,
  nunca PASS — sem prova legível não há aceite;
  (3) loginid começando com qualquer outro prefixo = conta REAL →
  PARAR tudo, só o dono decide o próximo passo.
  Repetir o registro no log de **cada** um dos 5 testes, pra cada
  aceite carregar sua própria prova de DEMO. **Formato do registro
  (dica do dono 04:50 09/12):** loginid **mascarado** — só o prefixo
  VRTC + os 4 últimos dígitos (ex.: `VRTC…1234`), nunca o loginid
  completo — seguido do **resultado da regra que bateu** (PASS, ou
  PARAR + qual das 3 regras). Auditoria clara sem expor a conta.
- **PASS:** tipo de conta confirmado como DEMO por três vias (painel +
  config + loginid VRTC registrado) antes de seguir para o Teste 1.

**Pré-condição comum:** instalador final montado pelo
`docs/PREP_INSTALADOR_FINAL.md` (checklist pré-build verde, prova do item 19
rodada), app instalado pelo `OmniDayTrade-Setup-<versao>.exe`, toggles do
Ajustes ligados (`demo96_sem_entradas_forcadas`, `demo96_vol_extrema_sombra`).

**Caminhos da build instalada** (InstallDir = `%USERPROFILE%\Documents\OmniDayTrade`):

| O quê | Onde |
|---|---|
| Log de ciclos (símbolo, votos dos 11, gate, motivo) | `work\cycle-log.jsonl` |
| stdout/stderr por episódio | `work\episodios\ep-<borda>-a<n>.{stdout,stderr}.txt` |
| Evidência de operações (receipt, profit_table, conta=DEMO) | `work\evidence\` e `work\ops\` |
| Toggles do Ajustes persistidos | `work\config-local.json` |
| Status ao vivo | painel local (abre com o app) |
| Alertas/update | `work\alerta-queda.json`, `work\update-status.json` |

## Teste 1 — trade completo com os 11 agentes (sinal → resultado)

- **Comando:** nenhum — deixar o contínuo rodar até a primeira entrada com
  quórum. Leitura:
  ```powershell
  Get-Content "$env:USERPROFILE\Documents\OmniDayTrade\work\cycle-log.jsonl" -Tail 20
  ```
- **Resultado esperado:** 1 trade DEMO liquidado ponta a ponta; a linha do
  ciclo mostra símbolo, direção, sinal (id/epoch), votos dos 11 agentes
  (9 votantes + Tokei como trava + Atlas como modificador, mesmo `cycle_id`),
  confidence consolidada e aprovação. Recusa documentada (sem quórum, com o
  toggle do item 1 ON) NÃO é falha: aguardar a próxima janela.
- **Onde ver o log:** `work\cycle-log.jsonl` (votos/gate),
  `work\evidence\` + `work\ops\` (receipt e settlement, conta=DEMO), painel.
- **PASS:** trade settled com os 11 papéis registrados no mesmo ciclo e
  journal `result` gravado (contract_id, won, epoch_close).

## Teste 2 — entrada bloqueada perto de notícia (trava Tokei)

- **Comando:** em janela com notícia High cobrindo uma moeda do par
  ranqueado (ou calendário indisponível), observar a borda e filtrar:
  ```powershell
  Get-Content "$env:USERPROFILE\Documents\OmniDayTrade\work\cycle-log.jsonl" -Tail 60 |
    Select-String 'gate_reason'
  ```
- **Resultado esperado:** nenhuma ordem sai; recusa com motivo de bloqueio
  Tokei (news High) ou `calendar_unknown`; motor segue os demais
  pares/janelas (sem HALT).
- **Onde ver o log:** `work\cycle-log.jsonl` (campo `gate_reason`), painel.
- **PASS:** 0 ordens na janela bloqueada + motivo correto registrado.

## Teste 3 — queda de internet (reconexão sozinha)

- **Comando:** com o contínuo rodando, desligar a rede do Windows por ~1
  minuto (ícone de rede → Wi-Fi desligado, ou desconectar o cabo) e religar.
  (Sem `Disable-NetAdapter`: exige admin e a regra é nunca pedir admin.)
- **Resultado esperado:** durante a queda o status registra `rede_desde`;
  na volta, reconexão automática em backoff em fatias (comportamento da
  #214, rede caindo NÃO vira HALT); o ciclo retoma na próxima janela sem
  intervenção.
- **Onde ver o log:** `work\cycle-log.jsonl` (recusas `sem_rede`/retomada),
  painel (status `rede_desde`).
- **PASS:** reconexão sozinha + retomada de ciclo, sem HALT e sem intervenção.

## Teste 4 — fechar/reabrir o app (memória preservada)

- **Comando:**
  ```powershell
  # ANTES de fechar: anotar toggles e estado
  Get-Content "$env:USERPROFILE\Documents\OmniDayTrade\work\config-local.json"
  ```
  Anotar também journal/placar no painel. Fechar o app (bandeja → sair, ou
  PARAR TUDO local) e reabrir pelo atalho **Iniciar-Omni**.
- **Resultado esperado:** boot verde com reconciliação de boot
  (`ODT_RECONCILIA_NO_BOOT=1` no perfil, sem HALT); journal, scorecard e
  medidor intactos; `config-local.json` segue `true`/`true` — prova
  instalada da persistência dos toggles (itens 1/21); memória dos agentes
  preservada (nunca podada).
- **Onde ver o log:** `work\config-local.json`, `work\episodios\` (stdout do
  boot novo), painel.
- **PASS:** memória idêntica antes/depois + boot sem HALT + toggles
  persistidos.

## Teste 5 — ~7h rodando sozinho (soak)

Roda com a configuração DECIDIDA 08/12 (seção 3 do PREP). É a evolução do
"~2h" do roteiro de 19/11 para a cobertura das 20 melhorias (#254).

- **Comando** (PowerShell do usuário, SEM admin; antes de abrir o app):
  ```powershell
  [Environment]::SetEnvironmentVariable('ODT_FLAG_STREAK_STAKE','1','User')
  [Environment]::SetEnvironmentVariable('ODT_FLAG_EXPOSICAO_MOEDA','1','User')
  [Environment]::SetEnvironmentVariable('ODT_FOREX_LIMITE_PERDA_DIARIA_USD','<10x a stake da sessao>','User')
  ```
  Abrir o app pelo atalho na MESMA sessão (ou reiniciar a sessão do Windows
  para o autostart herdar as envs — o launcher aplica `os.environ` +
  `_PERFIL_ENV_FIXA`). Toggles do Ajustes ON pela tela.
- **Resultado esperado:** ~7h sem HALT de sistema. Métricas (critérios já
  aprovados 22/11): CPU média < 5%, RAM p95 excluindo os 5 min iniciais,
  checagem de leak entre 30–60 e 90–120 min (meta de RAM histórica não é
  bloqueante). Token/sessão Deriv estáveis. Bloqueios **só-do-par**
  (unknown persistente → universo reduzido, `par_excluido_*` informativo —
  fatia 2b da #70) NÃO derrubam o teste: registrar e seguir. Limite diário
  atingido = recusa registrada, não encerramento precoce.
- **Onde ver o log:** `work\cycle-log.jsonl`, painel (status, medidor de
  acerto por recortes #253 ao final: par/hora/direção/agente), Gerenciador
  de Tarefas (RAM/CPU do processo).
- **Referência de desempenho do boot (ordem 02:51):** RAM/CPU do boot até
  o painel abrir ficam registrados em `work\evidence\boot-metricas.json`
  (amostras a cada 2s + resumo: segundos até o painel responder, RAM pico,
  CPU médio/pico), gerado por `installer\mede_boot_painel.ps1` no job dry
  do CI — usar como referência do comportamento esperado no boot do soak.
- **PASS:** ~7h contínuas sem HALT de sistema + métricas dentro dos
  critérios + medidor consultável ao final.

## Registro

Cada teste: resultado, hora, evidência (arquivos do work) e desvios no
Diário/Quadro. Qualquer FAIL: parar, diagnosticar antes de mexer, e o
aceite da versão final fica pendente do re-run do teste que falhou.
