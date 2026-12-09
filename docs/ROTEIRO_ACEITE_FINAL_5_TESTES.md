# ROTEIRO DE ACEITE FINAL — os 5 testes na build instalada (DEMO)

Base: roteiro mínimo de aceite decidido em 19/11 (critério oficial da versão
final), atualizado para a **build final instalada** (20 melhorias dentro,
painel Next 15.5.28) e para a configuração do teste longo DECIDIDA em 08/12
(issue #254). Os 5 testes já passaram na build antiga (11-21→25/11: 3 e 4
aprovados; 1 aprovado com a ressalva 1b da Fumi; 2 aprovado simulado com prova
live em 25/11; 5 aprovado com meta de RAM não-bloqueante) — esta é a re-roda
**oficial na versão final**, que vale como o aceite dela.

**Limites invioláveis (todos os testes):** somente conta DEMO (prova:
`is_virtual=1`, USD, conta pareada); stake = a fixa da sessão
(`ODT_FOREX_STAKE_USD`, definida pelo dono); REAL NUNCA ligado por agente —
só pelo clique do dono; STOP é dele (painel/sentinela), nunca dos agentes.

**Pré-condição comum:** instalador final montado pelo
`docs/PREP_INSTALADOR_FINAL.md` (checklist pré-build verde, prova do item 19
rodada), app instalado no PC do host, toggles do Ajustes ligados
(`demo96_sem_entradas_forcadas`, `demo96_vol_extrema_sombra`), envs da sessão
conforme a seção 3 do PREP.

## Teste 1 — trade completo com os 11 agentes (sinal → resultado)

1. Com o app instalado e o mercado forex aberto, deixar o contínuo rodar até
   a primeira entrada com quórum.
2. Verificar no `cycle-log.jsonl` do ciclo: símbolo, direção, sinal
   (id/epoch), **votos dos 11 agentes** (9 votantes + Tokei como trava +
   Atlas como modificador de confiança, mesmo `cycle_id`), confidence
   consolidada, aprovação e motivo do gate.
3. Verificar a evidência da operação (`evidence/evidence-<id>.json` +
   `ops/`): conta=DEMO, receipt gravado, settlement pela profit_table,
   journal `result`.
4. **PASS** = 1 trade DEMO liquidado ponta a ponta com os 11 papéis
   registrados no mesmo ciclo e journal `result` gravado (contract_id, won,
   epoch_close). Recusa documentada (sem quórum, com o toggle do item 1 ON)
   não é falha: é o comportamento decidido — aguardar a próxima janela.

## Teste 2 — entrada bloqueada perto de notícia (trava Tokei)

1. Em janela com notícia High cobrindo uma moeda do par ranqueado (ou
   calendário indisponível), observar a borda.
2. **PASS** = nenhuma ordem sai; o `cycle-log` registra a recusa com motivo
   de bloqueio Tokei (news High) ou `calendar_unknown`; o motor segue os
   demais pares/janelas (sem HALT).

## Teste 3 — queda de internet (reconexão sozinha)

1. Com o contínuo rodando, derrubar a rede do PC por ~1 minuto e religar.
2. **PASS** = reconexão automática em backoff em fatias (queda registrada com
   `rede_desde` no status, sem virar HALT — comportamento da #214); o ciclo
   retoma na próxima janela sem intervenção.

## Teste 4 — fechar/reabrir o app (memória preservada)

1. Anotar estado antes do fechamento: nº de linhas do journal, placar do
   scorecard, toggles do Ajustes (`config-local.json`).
2. Fechar o app completamente e reabrir.
3. **PASS** = boot verde (reconciliação de boot `ODT_RECONCILIA_NO_BOOT=1`
   do perfil, sem HALT); journal/scorecard/medidor intactos; toggles do
   Ajustes seguem `true`/`true` (prova da persistência do item 1/21 na build
   instalada); memória dos agentes crescendo, nunca podada.

## Teste 5 — ~7h rodando sozinho (soak)

Roda com a configuração DECIDIDA 08/12 (seção 3 do PREP: toggles ON,
`ODT_FLAG_STREAK_STAKE=1`, `ODT_FLAG_EXPOSICAO_MOEDA=1`,
`ODT_FOREX_LIMITE_PERDA_DIARIA_USD` = 10× a stake da sessão). É a evolução
do "~2h" do roteiro de 19/11 para a cobertura das 20 melhorias (#254).

1. Acompanhar RAM/CPU (critérios já aprovados: CPU média < 5%, RAM p95
   excluindo os 5 min iniciais, checagem de leak entre 30–60 e 90–120 min —
   meta de RAM histórica não é bloqueante, decisão registrada 22/11).
2. Token/sessão Deriv estáveis (reconexões registradas, sem perda de conta).
3. **PASS** = ~7h sem HALT de sistema. Bloqueios **só-do-par** (unknown
   persistente → universo reduzido, `par_excluido_*` informativo no drain —
   fatia 2b da #70) NÃO derrubam o teste: são o comportamento decidido e
   devem ser registrados. Limite diário atingindo = recusa registrada, não
   encerramento precoce. Medidor de acerto por recortes (#253) consultável
   ao final (par/hora/direção/agente).

## Registro

Cada teste: resultado, hora, evidência (arquivos do work-root) e desvios no
Diário/Quadro. Qualquer FAIL: parar, diagnosticar antes de mexer, e o
aceite da versão final fica pendente do re-run do teste que falhou.
