#!/bin/sh
# Roda os testes node do web com RELAY_BUILD setado (decisão registrada): o teste
# do placar breakeven roda sempre. Uso: sh scripts/run_web_tests.sh
set -e
cd "$(dirname "$0")/../web"
OUT=/tmp/relay-painel-build
npx --no-install tsc --ignoreConfig lib/relay-painel.ts --outDir "$OUT" --module commonjs --target es2022 --skipLibCheck
RELAY_BUILD="$OUT" node --test tests/relay-painel.test.mjs tests/relay-painel-real.test.mjs tests/relay-painel-acerto.test.mjs
