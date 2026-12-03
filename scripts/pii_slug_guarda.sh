#!/usr/bin/env bash
# scripts/pii_slug_guarda.sh - varredura UNICA de dados pessoais e datas de
# ordem. Mesma chamada no CI (guardas.yml, job pii-slug-guarda) e no pre_pr
# local (ordem do dono: pre_pr roda o mesmo script da guarda, nao grep
# proprio). rc=0 limpo; rc=1 achou ocorrencia.
set -uo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# shellcheck disable=SC2046
! grep -rniE 'fabio-henrique|-fabio|fabin|henrique|corr[eê]a|dono [0-9]{2}/[0-9]{2}' \
  $(git ls-files | grep -v '^vendor/' | grep -v '\.pyc$' | grep -v '^\.github/workflows/guardas.yml$' | grep -v '^\.github/workflows/release-instalador.yml$' | grep -v '^\.github/workflows/dry-windows.yml$' | grep -v '^\.github/workflows/release-please.yml$' | grep -v '^scripts/pii_slug_guarda.sh$') | grep -vi fabiuu
