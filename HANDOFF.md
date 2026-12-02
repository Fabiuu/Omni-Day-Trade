# HANDOFF fase 0 (medidor + flags) — uma fatia por sessao

Leia /home/vscode/codex_task_fase0.txt para as REGRAS completas (heredoc, sem subagentes, commit+push por grupo pequeno, zero PII, fail-closed, INVENTARIO no mesmo commit se o grafo mudar, suite full = Actions).

## Feito
- 0211458: engine/storage/medidor_acerto.py (agregacao por par/hora/direcao/agente) + tests/test_medidor_acerto.py
- 2781215: engine/storage/flags_episodio.py (ODT_FLAG_*: default ligada, invalida recusa, registro por episodio) + tests/test_flags_episodio.py
- f733e51 (WIP): rota readonly /continuo/medidor-acerto quase pronta em engine/api/continuo_readonly.py (+58) e medidor_acerto.py (+75); conftest.py ajustado

## Falta (nesta ordem, uma fatia por sessao)
1. Rota readonly: consertar o `import time` faltante (a sessao anterior parou aqui), apagar conftest.py.backup (lixo de sessao), rodar tests/test_medidor_acerto.py e tests/test_flags_episodio.py com /home/vscode/venv312/bin/pytest e commit+push
2. PR draft com gh (titulo sem PII, corpo com checklist das entregas) + comentar na issue #63 o que foi entregue SEM fechar a issue + reportar o URL

## Arquivos-alvo
- engine/api/continuo_readonly.py (rota)
- engine/storage/medidor_acerto.py, engine/storage/flags_episodio.py
- engine/storage/continuo_status.py (registro da rota, se aplicavel)
- tests/test_medidor_acerto.py, tests/test_flags_episodio.py

## Sessao 6 (01/12 22:38-23:04 EST)
- Fatia 1 em andamento: medidor_acerto.py + test_medidor_acerto.py modificados (rota readonly), SEM commit. Sessao morreu ~23:04 apos ~68k tokens ("Vou limpar o banco e testar novamente" e parou).
- Proxima sessao: continuar a fatia 1 (verificar o que mudou com git diff, rodar os 2 arquivos de teste com /home/vscode/venv312/bin/pytest, commit+push). Depois fatia 2 (PR draft + comentario na #63).

## Sessao 7 (Driver, 02/12 ~23:34 EST) — FATIA 1 FECHADA
- flags_episodio.py: FLAGS_VALIDAS agora com prefixo ODT_FLAG_ completo (bug: validacao comparava nome prefixado contra conjunto sem prefixo e recusava TODA flag); ValueError deliberado nao e mais embrulhado em flag_erro_; valida_flags_episodio agora mescla defaults (todas True) com env.
- medidor_acerto.py: _le_operacoes usa JOIN order_intents -> decisions -> signals (schema real conferido no omni.db do PC: order_intents NAO tem symbol/direction); antes o SELECT quebrava e o fail-closed escondia retornando 0 segmentos.
- tests: fixture recriada com signals+decisions coerentes e epochs UTC alinhados as horas esperadas; test_flags_conjunto_validas alinhado ao prefixo.
- continuo_readonly.py + arquivos novos: 18 F401 removidos (imports nao usados; nenhum side-effect/fixture/patch-target).
- INVENTARIO regenerado no mesmo commit (grafo mudou com os modulos novos).
- Local: 13 passed (medidor+flags), ruff F821/F401 limpo, test_inventario 3 passed. Prova final = Actions.
## Falta
1. Fatia 2: PR draft + comentario na issue #63 (sem fechar).
