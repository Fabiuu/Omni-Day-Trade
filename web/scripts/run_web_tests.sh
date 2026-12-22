#!/usr/bin/env bash
# Testes Node do painel (entram no gate). Uso: cd web && bash scripts/run_web_tests.sh
# Compila lib/relay-painel.ts para /tmp/relay-painel-build (caminho que os
# testes .mjs usam) e define RELAY_BUILD para o teste do placar breakeven.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${RELAY_BUILD:-/tmp/relay-painel-build}"
# tsc >= 5.9 exige --ignoreConfig com arquivos na linha de comando
IC="--ignoreConfig"
npx tsc lib/relay-painel.ts $IC --outDir "$OUT" --module commonjs --target es2022 --skipLibCheck
export RELAY_BUILD="$OUT"
T="npx tsc $IC --module commonjs --target es2022 --skipLibCheck"
$T app/api/forex/stop/route.ts app/api/forex/relay/trades/route.ts app/api/auth/confirm/route.ts lib/panel-auth.ts --outDir /tmp/auth-build
$T app/api/forex/stop/route.ts lib/panel-auth.ts --outDir /tmp/route-build
$T app/api/forex/status/route.ts lib/panel-auth.ts --outDir /tmp/route-build
$T app/api/forex/real-site/intencao/route.ts app/api/forex/real-site/confirmar/route.ts app/api/forex/real-site/desativar/route.ts lib/panel-auth.ts lib/relay-real.ts --outDir /tmp/route-build
$T app/api/forex/relay/command/route.ts lib/relay-real.ts lib/panel-auth.ts lib/panel-errors-server.ts --outDir /tmp/relay-build
$T middleware.ts lib/panel-auth.ts app/api/auth/google/route.ts app/api/auth/login/route.ts app/api/auth/callback/route.ts --outDir /tmp/v22x31-auth-build
$T --jsx preserve middleware.ts lib/panel-auth.ts app/api/auth/google/route.ts app/api/auth/callback/route.ts --outDir /tmp/v22x36-auth-build
export NODE_PATH="$PWD/node_modules"
export AUTH_BUILD=/tmp/v22x36-auth-build
$T lib/erros-painel.ts --outDir /tmp/erros-painel-build
$T lib/invalid-parse-painel.ts --outDir /tmp/invalid-parse-painel-build
$T lib/credencial-leitura.ts --outDir /tmp/cred-build
$T lib/frescor-painel.ts --outDir /tmp/frescor-build
$T lib/fonte-painel.ts --outDir /tmp/fonte-painel-build
$T lib/halt-painel.ts --outDir /tmp/halt-painel-build
$T lib/abstain-painel.ts --outDir /tmp/abstain-painel-build
$T lib/calibracao-faixa-painel.ts --outDir /tmp/calibracao-faixa-painel-build
$T lib/ajustes-demo96.ts --outDir /tmp/ajustes-demo96-build
$T lib/modo-real.ts --outDir /tmp/modo-real-build
$T lib/i18n.ts --outDir /tmp/i18n-build
$T lib/primeiro-uso.ts --outDir /tmp/primeiro-uso-build
$T lib/atualizacao.ts --outDir /tmp/atualizacao-build
$T lib/sessoes-painel.ts --outDir /tmp/sessoes-painel-build
node --test tests/*.test.mjs
