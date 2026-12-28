#!/usr/bin/env bash
# scripts/pii_slug_guarda.sh - varredura UNICA de dados pessoais e datas de
# ordem. Implementacao em scripts/pii_slug_guarda.py (termos pessoais so
# como hashes sha256 normalizados, nenhum nome em texto claro no repo).
#   bash scripts/pii_slug_guarda.sh            # repo inteiro (CI / pre_pr completo)
#   bash scripts/pii_slug_guarda.sh <arquivos> # so os arquivos dados (pre_pr --incremental)
#   bash scripts/pii_slug_guarda.sh --evidencia <arquivo>
# rc=0 limpo; rc=1 achou ocorrencia.
set -uo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$(command -v python3 || command -v python || true)"
[ -n "$PY" ] || { echo "pii-guarda: python nao encontrado" >&2; exit 2; }
exec "$PY" "$DIR/pii_slug_guarda.py" "$@"
