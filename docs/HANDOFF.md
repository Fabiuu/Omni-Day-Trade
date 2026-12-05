# HANDOFF - migracao do dev Codespace -> Cloud Shell (atualizado 2026-12-04 21:15 EST / 23:15 BRT)

Sem segredos, sem dados pessoais. Segredos (omni-keys.env, token Deriv, token GitHub, .env do FCC) so por scp/SSH, chmod 600, nunca no git, nunca em log ou chat.

## ATUALIZACAO 21:15 EST (leia primeiro)
Codespace (cota 100%, 23:06 BRT): conferido 21:11 EST, 2 worktrees limpos (main, ui-painel), stash 0, 0 commits so-locais (git log --branches --not --remotes vazio; cada branch local esta contida em pelo menos um remoto). Nada sem push. Nao apagar o Codespace antes do dono conferir tudo no GitHub.
Branches no GitHub (SHA curto): main 4284347 | ui/painel-novo e82e4ed (PR #153) | handoff/cloudshell-20261204 (este doc) | wip/w31-patch 4ca9df2 | archive/feat-precisa-ok-gate 3d05157 | archive/feat70-reconcilia-recibo b9b4f6d | chore/bootstrap-sh 531ba32 (scripts/bootstrap.sh, sem PR ainda) | painel-producao-manual 22fa84d (fantasma da Quest: NUNCA apagar nem dar push).
Arquivos fora do git do Codespace: repo PRIVADO Fabiuu/OmniDayT, branches archive/codespace-home-20261204 (6b27cc2) e archive/home-cloudshell-20261204 (4af35e0), gitleaks 0. O que NAO esta em git: backup de 182 MB do HOME do Cloud Shell antigo (Drive do dono, pasta "Omni Day T", subpasta cloudshell-home-bundle-20261204, 8 partes .part00-.part07, cat para remontar, md5 do tar e713880b) e assets do hidraup-apresentacao (Drive, pasta "Hidraup Arquivos").
Ambiente novo (Cloud Shell, 2 vCPU, 7,8 GiB RAM, /home 4,8 GB: vigiar disco; acima de 85% limpar .next/cache e caches npm/pip):
- Codex: CODEX_HOME=~/.codex-odt (login ChatGPT por device auth, fora de qualquer repo), binario em ~/.local/bin. Node v22 e uv em ~/.local. Um Codex so, dentro de tmux.
- FCC: proxy Alishahryar1/free-claude-code v6.19.0 (uv tool) + support/fcc-compat-6.19.0/compat.patch aplicado (hashes originais conferidos, regression.py passou), em 127.0.0.1:8082, tmux "fcc", config ~/.fcc/.env (chmod 600, do Drive, nao vai pro git). Cadeia testada HTTP 200: deepseek-v4.1-flash (primario), glm-5.3-flash, minimax-m3.1-flash, groq qwen3.8-27b, kilo nemotron-3.5-lightning, kilo nemotron-3-ultra (garantido). Logs do FCC em ~/.fcc/logs e ~/logs-fcc.
- Launcher com fallback nativo -> FCC (cota/429 do ChatGPT): ~/odt-launcher/odt_codex.py (estado ~/.odt-launcher, log ~/logs-odt/launcher-troca.log), fora de repo. codex_pronto.py original do dono preservado em ~/odt-launcher.
- Repos: ~/Omni-Day-Trade (main) e ~/ui-painel (worktree ui/painel-novo), cada um com .venv; scripts/bootstrap.sh reproduz tudo. Token GitHub: ~/.segredos/gh_token (chmod 600, ja existente, nunca criar outro).
- Dev dali em diante: Cloud Shell. ui/painel-novo segue la.
PR #153 (ui/painel-novo e82e4ed): label precisa-ok posta pelo dono, so ele tira. CI verde exceto gate (design); junit B=0 (12837 testes, 0 falhas). Faltam so no Vercel/Production: PANEL_OWNER_EMAIL (dono confirmando; PANEL_BASE_URL ja criada). NOVO ITEM do #153 ANTES do merge: ODT_RELAY_HMAC_SECRET vazio tem que FALHAR FECHADO (web/lib/relay-real.ts e web/app/api/forex/relay/command/route.ts hoje usam `|| ''`): commit proprio, teste vermelho primeiro, mudar so o fail-closed, diff ao dono antes do push. Pendencias de PR do front (Muse): icones do rodape (6) so voltam se ligados a funcao real ja existente; nota de PR: pilula Backup depende de /api/backup/status do PC local (some no preview Vercel por falta de dado, honesto); velas esparsas = escala de preco, nao CSS.
PRs abertos: #153 (painel), #155 (deps pip), #72 (release-please 1.1.0-beta.1), #43-#50 (dependabot).
Quadro (so registrar): diagnostico completo do gate sem corte de 500 chars; launcher espacar episodios com mercado fechado; rc=6 por gate contar como "recusa do gate", nao erro. Mercado: Deriv fecha sexta ~15:55 EST (20:55 GMT) e reabre domingo 19:00 EST (2026-12-07 00:00 GMT); candles voltam la.
Fila apos o #153: (1) HMAC fail-closed (acima), (2) PR do bootstrap.sh (diff ao dono; branch chore/bootstrap-sh ja pushada), (3) PR protecoes em REAL, (4) instalador final, depois o resto da lista abaixo.

---- (abaixo: versao original de 20:30 EST, mantida como historico) ----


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
Baseline: guarde o md5 de ~/omni-keys.env só localmente (não registrado aqui). Core-h: corte 20:45 EST no Codespace (nao se aplica ao Cloud Shell).

## Estado da ~/fila e ~/logs
/workspaces/fila e /workspaces/logs estao VAZIAS (checado 20:25). Nao ha ~/fila nem ~/logs no HOME. Nada a migrar.

## Docs externos
Quadro (Google Doc) 1ogeZRuwfeULWPR8quJScZAOOterEixXaoVzHkLS7rSE; Diario 18BrSi79a79T6jDO-LzIt-DMpwK4QZFZFc_rnS76m2dM.

## Vigia do PC
READ-ONLY, a cada 30 min, silenciosa se normal. Ultima: 20:23 EST normal (0 trios NULL, sem contratos abertos, HALT False). Mercado fecha ~19:00 BRT; reabre segunda 00:00 UTC.
