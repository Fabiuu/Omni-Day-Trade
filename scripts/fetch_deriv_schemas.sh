#!/usr/bin/env bash
# Baixa os esquemas JSON oficiais da API da Deriv (config/v3) para docs/deriv-api-schemas/.
# O repositório deriv-com/deriv-api-docs nao declara licenca, por isso NAO distribuimos
# os arquivos no nosso repo — cada um baixa o seu. Uso: bash scripts/fetch_deriv_schemas.sh
set -euo pipefail
DEST="$(dirname "$0")/../docs/deriv-api-schemas"
TMP="$(mktemp -d)"
git clone -q --depth 1 --filter=blob:none --sparse https://github.com/deriv-com/deriv-api-docs "$TMP/repo"
( cd "$TMP/repo" && git sparse-checkout set config/v3 )
mkdir -p "$DEST"
cp -r "$TMP/repo/config/v3/." "$DEST/"
rm -rf "$TMP"
echo "Esquemas em $DEST ($(du -sh "$DEST" | cut -f1)). Fonte: github.com/deriv-com/deriv-api-docs"
