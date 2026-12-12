#!/usr/bin/env bash
# scripts/pre_pr.sh - checagem UNICA antes de abrir/atualizar PR (issue: #103 passou
# no pre-pr manual com test_revisao_cobre_todos_do_inventario vermelho).
# Regra: roda os testes de docs/inventario INTEIROS (lista abaixo), nao so a
# regeneracao. Falhou qualquer passo = nao abre o PR.
#   bash scripts/pre_pr.sh [base]                # COMPLETO (gate, 1x por commit, ~2 min)
#   bash scripts/pre_pr.sh --incremental         # RAPIDO (hook, so arquivos tocados, segundos)
# O modo --incremental (T5) confere so o que foi tocado na arvore de trabalho
# (staged + unstaged + untracked, sem deletados): ruff nos .py tocados, PII
# nos arquivos tocados (mesmo script da guarda), BOM/ASCII ao tocar .ps1
# e a tabela de flags (que ja
# era o hook pre-commit). Ele NAO roda as listas pesadas de pytest (passos
# 5/5.5), a geracao do inventario (~15 s) nem os web-tests: o COMPLETO
# continua sendo o gate, 1x por commit, e cobre tudo isso. Incremental OK
# nao dispensa o completo.
#   bash scripts/pre_pr.sh [base]     # base padrao: origin/main
# #272: pipefail em TODO o script — falha de guarda no meio de um
# pipeline (ex.: guarda | tail) derruba o gate; sem ele o rc lido era
# o do tail (falso verde, incidente da #271). Travado por
# tests/test_guarda_pre_pr_pipefail.py (nao remover esta linha).
set -uo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
INCREMENTAL=0
if [ "${1:-}" = "--incremental" ]; then INCREMENTAL=1; shift; fi
BASE="${1:-origin/main}"
PY="$(command -v python3)"
[ -x "$REPO_ROOT/.venv/bin/python" ] && PY="$REPO_ROOT/.venv/bin/python"
FALHAS=0
falha() { echo "pre_pr: FALHA: $*" >&2; FALHAS=$((FALHAS+1)); }

checa_ps1_tocado() {
  local alterados nao_rastreados=''
  local filtro=':(icase)*.ps1'
  if ! alterados=$(git diff --no-renames --name-only "$@" -- "$filtro"); then
    falha "nao foi possivel identificar alteracoes de PowerShell"
    return
  fi
  if [ "$INCREMENTAL" -eq 1 ]; then
    if ! nao_rastreados=$(git ls-files --others --exclude-standard -- "$filtro"); then
      falha "nao foi possivel identificar PowerShell nao rastreado"
      return
    fi
  fi
  if [ -n "$alterados$nao_rastreados" ]; then
    echo 'pre_pr: PowerShell alterado; conferindo BOM ou ASCII'
    "$PY" -m pytest -q -p no:cacheprovider tests/test_v22n_painel_v4.py::test_ps1_bom_ou_ascii || falha "PowerShell sem BOM ou ASCII (test_ps1_bom_ou_ascii)"
  fi
}

# --incremental (T5): so arquivos tocados, em segundos. Retorna antes do
# caminho completo; nada abaixo daqui roda neste modo.
if [ "$INCREMENTAL" -eq 1 ]; then
  echo "pre_pr: incremental: arquivos tocados (vs HEAD + untracked):"
  if ! DIFF_TOCADOS=$(git diff --name-only --diff-filter=d HEAD 2>&1); then
    falha "incremental: git diff HEAD falhou ($DIFF_TOCADOS)"
    echo "pre_pr: incremental: 1 falha(s)" >&2; exit 1
  fi
  if ! NAO_RASTREADOS=$(git ls-files --others --exclude-standard 2>&1); then
    falha "incremental: git ls-files --others falhou ($NAO_RASTREADOS)"
    echo "pre_pr: incremental: 1 falha(s)" >&2; exit 1
  fi
  mapfile -t TOCADOS < <(printf '%s\n%s\n' "$DIFF_TOCADOS" "$NAO_RASTREADOS" | sort -u)
  # Guarda de codificacao considera tambem .ps1 deletado/renomeado.
  checa_ps1_tocado HEAD
  # Outras guardas usam so arquivos que existem.
  mapfile -t TOCADOS < <(for f in "${TOCADOS[@]}"; do [ -n "$f" ] && [ -f "$f" ] && printf '%s\n' "$f"; done)
  if [ "${#TOCADOS[@]}" -eq 0 ] && [ "$FALHAS" -eq 0 ]; then echo "pre_pr: incremental: nada tocado, OK"; exit 0; fi
  printf '  %s\n' "${TOCADOS[@]}"
  # ruff F821/F401 so nos .py tocados (mesma resolucao do passo 6; sem .py, pula)
  mapfile -t PYS_INC < <(printf '%s\n' "${TOCADOS[@]}" | grep '\.py$' || true)
  if [ "${#PYS_INC[@]}" -gt 0 ]; then
    if ! "$PY" -m ruff --version >/dev/null 2>&1; then for RF in /tmp/rf "$HOME/.local/ruff"; do if [ -d "$RF" ]; then export PYTHONPATH="$RF${PYTHONPATH:+:$PYTHONPATH}"; "$PY" -m ruff --version >/dev/null 2>&1 && break; fi; done; fi
    if "$PY" -m ruff --version >/dev/null 2>&1; then
      if ! "$PY" -m ruff check --select F821,F401 "${PYS_INC[@]}"; then
        falha "ruff incremental"
        # #278: sugestao, NAO aplicada (pre_pr nunca roda --fix)
        echo "pre_pr: sugestao (NAO aplicada): $PY -m ruff check --fix --select F821,F401 <arquivos>; confira 'git diff --stat' antes do commit" >&2
      fi
    else
      falha "ruff nao instalado: o job f821-f401 do CI roda ruff; instale (pip install ruff, ou pip install --target ~/.local/ruff ruff (tambem aceito: /tmp/rf)) e rode de novo"
    fi
  fi
  # PII so nos arquivos tocados (mesmo script da guarda, com args)
  if [ "${#TOCADOS[@]}" -gt 0 ]; then
    bash scripts/pii_slug_guarda.sh "${TOCADOS[@]}" || falha "pii-slug-guarda incremental (scripts/pii_slug_guarda.sh)"
  fi
  # tabela de flags (mesma chamada do hook pre-commit; rapida)
  bash scripts/checa_flags_tabela.sh >/dev/null 2>&1 || falha "docs/FLAGS_OPT_IN.md difere da geracao (scripts/checa_flags_tabela.sh)"
  [ "$FALHAS" -eq 0 ] && echo "pre_pr: incremental: OK" && exit 0
  echo "pre_pr: incremental: $FALHAS falha(s)" >&2; exit 1
fi

# 1) base atualizada (merge skew: o PR so vale contra a main atual)
git fetch -q origin main 2>/dev/null || echo "pre_pr: AVISO: fetch da main falhou, base pode estar velha" >&2
if ! git merge-base --is-ancestor "$BASE" HEAD; then
  falha "HEAD nao contem $BASE (branch atras da main): atualize por merge e rode de novo"
fi

# 2) nada fora de stage/commit
[ -z "$(git status --porcelain)" ] || falha "ha modificacao/arquivo nao commitado (git status)"

# 3) arquivos do PR
echo "pre_pr: arquivos do PR (git diff --name-only $BASE...HEAD):"
git diff --name-only "$BASE"...HEAD | sed 's/^/  /'
checa_ps1_tocado "$BASE"...HEAD

# 3.5) varredura pii-slug: MESMO script da guarda do CI (ordem do dono:
# pre_pr roda o script da guarda pii-slug, nao grep proprio)
bash scripts/pii_slug_guarda.sh || falha "pii-slug-guarda (scripts/pii_slug_guarda.sh)"

# 4) docs gerados batem com a geracao
TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
"$PY" scripts/inventario_modulos.py --out "$TMP" >/dev/null 2>&1 || falha "scripts/inventario_modulos.py falhou"
cmp -s "$TMP" docs/INVENTARIO_MODULOS.md || falha "docs/INVENTARIO_MODULOS.md difere da geracao (rode scripts/inventario_modulos.py --out docs/INVENTARIO_MODULOS.md)"
bash scripts/checa_flags_tabela.sh >/dev/null 2>&1 || falha "docs/FLAGS_OPT_IN.md difere da geracao (scripts/checa_flags_tabela.sh)"

# 5) testes de docs/inventario + manifesto de guardas (test_guardas_lista_completa: teste novo com 'guarda' no nome tem de entrar em tests/guardas.txt) INTEIROS (cada um inteiro, nao so regeneracao)
TESTES_DOCS=(
  tests/test_inventario_modulos.py
  tests/test_revisao_modulos_cobre_inventario.py
  tests/test_flags_opt_in_tabela.py
  tests/test_modulos_legado_parados.py
  tests/test_v22x37zz32_checa_modulos.py
  tests/test_guardas_lista_completa.py
  tests/test_pre_pr_testes_modulos.py
  tests/test_pre_pr_reprodutibilidade.py
  # ordem registrada 03/12: migracoes INTEIRO no subset — o assert de
  # flags default-off (FLAGS_DEFAULT_DESLIGADA) so quebra aqui, nao nos
  # testes rapidos; pega local o que a suite completa pegou no item 15
  tests/test_migracoes_user_version.py
)
"$PY" -m pytest -q -p no:cacheprovider "${TESTES_DOCS[@]}" || falha "testes de docs/inventario falharam"

# 5.1) testes do instalador (ordem do patch da Instinct, #263): 16 arquivos,
# 79 testes, ~2 s. Roda logo apos os testes de docs, antes das guardas
# estaticas. Falhou qualquer um = "testes do instalador falharam".
TESTES_INSTALADOR=(
  tests/test_backup_horario_instalador_pacote7.py
  tests/test_backup_rotacao_instalador_pacote7.py
  tests/test_desinstalacao_pacote7.py
  tests/test_evidencia_zip_pacote7.py
  tests/test_icone_oficial.py
  tests/test_instalador_pipeline_t10.py
  tests/test_installer_updater.py
  tests/test_iss_guarda_pre_push.py
  tests/test_item34_migracao_sem_perda.py
  tests/test_tarefas_unicas_pacote7.py
  tests/test_tray_arglist_pacote7.py
  tests/test_update_over_install.py
  tests/test_updater_checar_pacote7.py
  tests/test_v22x351_instalador_fixes.py
  tests/test_v22x37u_backup_tarefa_instalador.py
  tests/test_versao_build_pacote7.py
)
"$PY" -m pytest -q -p no:cacheprovider "${TESTES_INSTALADOR[@]}" || falha "testes do instalador falharam"

# 5.5) guardas ESTATICAS do full (ordem registrada 03/12): estaticas e
# rapidas (~10 s no conjunto), pegam no pre_pr o que antes so o full via
# (ex.: filtro path posix; contrato do status do relay). Cobertura travada
# por tests/test_pre_pr_cobre_guardas_estaticas.py: toda test_guarda_*.py
# nova entra aqui.
GUARDAS_ESTATICAS=(
  tests/test_arquivos_rastreados_sem_git.py
  tests/test_filtros_path_posix.py
  tests/test_guarda_fallbacks_ast.py
  tests/test_guarda_golden_replay_so_em_fixtures.py
  tests/test_guarda_is_symlink_ratchet.py
  tests/test_guarda_lock_unico.py
  tests/test_guarda_lock_unico_coletor.py
  tests/test_guarda_partida_news_db.py
  tests/test_guarda_pre_pr_nodeids_existem.py
  tests/test_guarda_pin_literal.py
  tests/test_guarda_pre_pr_pipefail.py
  tests/test_guarda_ruff_sem_fix.py
  tests/test_guarda_stake_privado_sem_escrita.py
  tests/test_guarda_transport_legado_sem_import.py
  tests/test_guarda_workflows_yaml.py::test_workflows_yaml_parseiam
  tests/test_guarda_workflows_yaml.py::test_workflow_yaml_quebrado_e_detectado
  tests/test_relay_contrato_schema.py
  tests/test_forex_host_context_roles.py
  tests/test_pin_opentelemetry_api.py
  tests/test_forex_demo_host.py::test_static_host_has_no_order_import_or_invocation
  tests/test_forex_public_catalog_receipt.py::test_no_essential_asserts_and_import_surface
  tests/test_panel_receiver_fixture.py::test_no_effect_imports
  tests/test_personal_app_readiness.py::test_no_effect_import_surface
)
"$PY" -m pytest -q -p no:cacheprovider "${GUARDAS_ESTATICAS[@]}" || falha "guardas estaticas falharam"

# 5.6) feedback por modulo do diff (aditivo ao CI suite-completa).
# Sem teste correspondente, roda FULL localmente; na CI de PR, a suite
# oficial roda em paralelo no mesmo commit, fora do limite de 10 min daqui.
SELETOR_FLAGS=()
[ "${PRE_PR_CI_OFICIAL:-0}" = 1 ] && SELETOR_FLAGS+=(--ci)
"$PY" scripts/pre_pr_testes_modulos.py "$BASE" "${SELETOR_FLAGS[@]}" || falha "testes por modulo (pre_pr_testes_modulos.py)"

# 5.7) item 416: o mesmo comando roda localmente e no workflow pre-pr.
"$PY" scripts/pre_pr_reprodutibilidade.py || falha "reprodutibilidade do tar do runner (item 416)"

# 6) ruff F821/F401 nos .py alterados (mesmo escopo do job f821-f401 do CI)
# #278: pre_pr e CI rodam SOMENTE 'ruff check'; --fix nunca e aplicado
# aqui. Fix manual usa --select explicito e confere 'git diff --stat'
# antes do commit; a sugestao abaixo imprime o comando exato, sem aplicar.
if ! "$PY" -m ruff --version >/dev/null 2>&1; then for RF in /tmp/rf "$HOME/.local/ruff"; do if [ -d "$RF" ]; then export PYTHONPATH="$RF${PYTHONPATH:+:$PYTHONPATH}"; "$PY" -m ruff --version >/dev/null 2>&1 && break; fi; done; fi
if "$PY" -m ruff --version >/dev/null 2>&1; then
  mapfile -t PYS < <(git diff --name-only --diff-filter=d "$BASE"...HEAD | grep '\.py$')
  if [ "${#PYS[@]}" -gt 0 ]; then
    if ! "$PY" -m ruff check --select F821,F401 "${PYS[@]}"; then
      falha "ruff"
      # #278: sugestao, NAO aplicada (pre_pr nunca roda --fix)
      echo "pre_pr: sugestao (NAO aplicada): $PY -m ruff check --fix --select F821,F401 <arquivos>; confira 'git diff --stat' antes do commit" >&2
    fi
  fi
else
  falha "ruff nao instalado: o job f821-f401 do CI roda ruff; instale (pip install ruff, ou pip install --target ~/.local/ruff ruff (tambem aceito: /tmp/rf)) e rode de novo"
fi

# 7) testes node do web: MESMO script do job web-tests do CI, so se o PR toca web/.
#    Fail-closed: se o git diff falhar (BASE nao resolve, fetch raso), roda os testes e loga o motivo.
if DIFF_WEB=$(git diff --name-only "$BASE"...HEAD 2>&1); then
  if printf '%s\n' "$DIFF_WEB" | grep -q '^web/'; then RODAR_WEB=1; else RODAR_WEB=0; fi
else
  echo "pre_pr: AVISO: git diff $BASE...HEAD falhou ($DIFF_WEB); rodando web-tests por seguranca (fail-closed)" >&2
  RODAR_WEB=1
fi
if [ "$RODAR_WEB" -eq 1 ]; then
  if [ ! -d web/node_modules ]; then
    falha "web/node_modules ausente: rode 'cd web && npm ci' e repita (pre_pr nao instala nada sozinho)"
  else
    ( cd web && bash scripts/run_web_tests.sh ) || falha "web-tests (web/scripts/run_web_tests.sh)"
  fi
fi

[ "$FALHAS" -eq 0 ] && echo "pre_pr: OK" && exit 0
echo "pre_pr: $FALHAS falha(s)" >&2; exit 1
