#!/usr/bin/env bash
# f9s (decisão registrada): build do painel como export estatico (out/).
# Uso: bash scripts/build_painel_export.sh <dir-build>
#   <dir-build>: copia de web/ onde roda npm ci + build (ex.: /tmp/web-build-v7)
# O modo export NAO aceita route handlers: web/app/api e movido para
# _api_node durante o build e devolvido ao final (trap garante).
# O padrao do repo (standalone) NAO muda: este script e opt-in.
set -euo pipefail
DIR="${1:?uso: build_painel_export.sh <dir-build>}"
cd "$DIR"
if [ -d app/api ]; then mv app/api _api_node; fi
restore() { if [ -d _api_node ]; then mv _api_node app/api; fi; }
trap restore EXIT
PAINEL_EXPORT=1 npm run build
test -f out/index.html
echo "EXPORT_OK $(ls out | head -3 | tr '\n' ' ')"
