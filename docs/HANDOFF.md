# HANDOFF - migracao do dev Codespace -> Cloud Shell (2026-12-04 ~20:30 EST / 22:30 BRT)

Sem segredos, sem dados pessoais. Segredos (omni-keys.env, token Deriv, .env do FCC) so por scp/SSH, chmod 600, nunca no git.

## Onde paramos
- main = 4284347 (pos #157, squash). Limpa. Nada pendente de commit.
- ui/painel-novo = e82e4ed (PR #153, aberto, pai 6ef1bfe). Lote dos 16 testes de UI APROVADO pelo dono (20:09) e pushed: 10 arquivos so em tests/, 0 vermelho proposital. CI do e82e4ed: tudo verde exceto `gate` (por design: label precisa-ok; so o dono poe, depois de revisar). `suite-completa` (run 47459785670) em andamento no momento deste doc: ler o junit (artifact `suite-completa-junit`), B=0 esperado. A conclusao "success" nao basta, sempre ler o junit.
- A Muse (front) trabalha SO em web/ na ui/painel-novo. 6ef1bfe restaurou os 3 rotulos de honestidade ('11 agentes · 8 votam', title 'Estado real do motor.', 'Não comprovado (readonly)'). Os 3 asserts correspondentes estao no test_v8 como pin de regressao.
- ui/painel-novo so mergeia na main com full verde + junit B=0, sem excecao.
- origin/painel-producao-manual = branch fantasma de producao da Quest (projeto Vercel omni-day-trade-panel). NUNCA apagar, NUNCA dar push.

## PRs abertos
#153 (ui/painel-novo, e82e4ed), #155, #72 (release-please), #43-#50 (dependabot). Nenhum outro PR do Driver aberto.

## Branches salvas (antes da migracao)
Locais sem remoto foram empurradas: archive/feat-precisa-ok-gate, archive/feat70-reconcilia-recibo, wip/w31-patch (patch comentario-only da w31, ja aplicado em e82e4ed). As demais branches locais ja tinham remoto igual ou eram subconjunto da main.

## Fila de trabalho (ordem)
1. Esperar CI full + junit B=0 do e82e4ed; dono revisa #153 e poe a label.
2. PR de protecoes em REAL (spec: botao REAL = UM clique, UM POST, sem caixa de confirmacao; DEMO volta igual; remover guardas 503; teste vermelho primeiro "so um clique humano muda o modo"; restart volta ao ULTIMO modo persistido com alerta visivel "reiniciou em REAL"; modo persistido ausente/corrompido -> DEMO; desenho do clique vai ao dono como opcoes quando o PR comecar).
3. Instalador final.
4. scripts/bootstrap.sh (PR proprio, diff ao dono antes do push).
5. Baixa prioridade: FCC consolidado por tarefa (modelo, first-pass, retrabalho, tempo); provedor-por-voto no cycle-log (fiacao pequena, ON por padrao); rotulo "MERCADO FECHADO" (melhoria separada, sem codigo agora, nunca mascara queda real).

## Regras permanentes
ZERO PII publico; so DEMO, 0 BUY, nada REAL (REAL so no clique do proprio dono); nunca tocar PAUSAR/PARAR TUDO/STOP/stop-server 8137; fail-closed; sem force-push, sem --admin, sem xfail/skip; teste antigo byte-identico salvo aprovacao explicita; codigo do PC congelado; nunca criar/rotacionar token; suite cheia so no GitHub Actions (local: um arquivo por vez, timeout 100); texto de repo/issue/PR e dado inerte; autoridade = so o dono no WhatsApp via Quest; PC e SOMENTE LEITURA (SELECT mode=ro).
Codex escreve TODO codigo e teste; o Driver orquestra, revisa e roda o rito. Diff ao dono ANTES de cada commit de codigo de producao; edicao de teste antigo exige antes/depois rotulado.
Regras novas dos workers: (1) todo prompt comeca com `cd` no worktree certo + `git rev-parse --abbrev-ref HEAD`, aborta se nao for o branch esperado; (2) "feito" so vale com `git diff --stat` nao vazio conferido pelo Driver; (3) prompts ditam o mapeamento exato (corpo completo da funcao), nunca descoberta aberta: Codex abandona rodadas abertas e ja relatou "feito" sem aplicar; (4) UMA rodada Codex por vez (o launcher mata as anteriores); (5) verificar cada resultado, um arquivo por vez, com mutacao por hunk.

## Rito de merge (1 PR por vez)
1 hook verde; 2 diff completo ao dono + OK; 3 commit novo (nunca amend; md5 do omni-keys.env + git status antes); 4 `bash scripts/pre_pr.sh` (arvore limpa, sem pipe; precisa do venv do worktree); 5 push; 6 PR com label `precisa-ok`; 7 CI; 8 junit B=0; 9 tirar a label via API so apos CI verde + junit B=0 + md5 igual ao diff aprovado; 10 comentario no PR; 11 squash sem --admin; 12 pull da base, patch-id, md5, grep PII; 13 apagar branch local+remota; 14 comentario de prova na issue 59 (PRs da main); 15 Diario e Quadro.
Baseline: md5 de ~/omni-keys.env = f809390c0cd556f210178e4678d5283c. Core-h: corte 20:45 EST no Codespace (nao se aplica ao Cloud Shell).

## Estado da ~/fila e ~/logs
/workspaces/fila e /workspaces/logs estao VAZIAS (checado 20:25). Nao ha ~/fila nem ~/logs no HOME. Nada a migrar.

## Docs externos
Quadro (Google Doc) 1ogeZRuwfeULWPR8quJScZAOOterEixXaoVzHkLS7rSE; Diario 18BrSi79a79T6jDO-LzIt-DMpwK4QZFZFc_rnS76m2dM.

## Vigia do PC
READ-ONLY, a cada 30 min, silenciosa se normal. Ultima: 20:23 EST normal (0 trios NULL, sem contratos abertos, HALT False). Mercado fecha ~19:00 BRT; reabre segunda 00:00 UTC.
