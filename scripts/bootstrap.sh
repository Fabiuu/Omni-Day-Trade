#!/usr/bin/env bash
# scripts/bootstrap.sh - sobe um ambiente de dev novo com um comando.
# Idempotente. Sem token/segredo aqui dentro. Tudo no $HOME (sem sudo, sem /usr).
#
# Uso:  bash scripts/bootstrap.sh [--sem-web] [--sem-codex] [--sem-smoke] [WORKTREE ...]
#   Sem WORKTREE: usa a raiz do repo onde o script esta. Com varios: um .venv por worktree
#   (um ambiente quebrado nao derruba os outros).
# Segredos (omni-keys.env, tokens, .env do FCC) NAO sao tratados aqui: chegam por scp via SSH,
# chmod 600, fora do git.
set -euo pipefail

WEB=1; CODEX=1; SMOKE=1; TREES=()
for a in "$@"; do
  case "$a" in
    --sem-web) WEB=0 ;;
    --sem-codex) CODEX=0 ;;
    --sem-smoke) SMOKE=0 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) TREES+=("$a") ;;
  esac
done
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ ${#TREES[@]} -eq 0 ] && TREES=("$REPO_ROOT")

log(){ printf '[bootstrap] %s\n' "$*"; }
falta(){ printf '[bootstrap] ERRO: %s\n' "$*" >&2; exit 1; }

# 1) deps do sistema: so verifica (sem sudo). Instalar o que faltar pelo gerenciador da maquina.
for c in git python3 node npm; do
  command -v "$c" >/dev/null 2>&1 || falta "'$c' nao encontrado no PATH (instale antes; sem sudo aqui)"
done
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || falta "python3 >= 3.10 necessario"
log "git $(git --version | cut -d' ' -f3), python $(python3 -V | cut -d' ' -f2), node $(node -v), npm $(npm -v)"
log "disco livre em \$HOME: $(df -h "$HOME" | awk 'NR==2{print $4}')"

# 2) venv por worktree com requirements travados
for T in "${TREES[@]}"; do
  [ -f "$T/requirements.txt" ] || falta "requirements.txt ausente em $T"
  if [ ! -x "$T/.venv/bin/python" ]; then
    log "criando venv em $T/.venv"
    python3 -m venv "$T/.venv"
  fi
  # pip so reinstala o que mudou; --no-cache-dir poupa disco
  REQS=(-r "$T/requirements.txt")
  [ -f "$T/requirements-dev.txt" ] && REQS+=(-r "$T/requirements-dev.txt")
  "$T/.venv/bin/python" -m pip install -q --disable-pip-version-check --no-cache-dir "${REQS[@]}"
  log "venv ok: $T/.venv"
done

# 3) deps web (npm ci usa o package-lock travado)
if [ "$WEB" = 1 ]; then
  for T in "${TREES[@]}"; do
    if [ -f "$T/web/package-lock.json" ]; then
      log "npm ci em $T/web"
      (cd "$T/web" && npm ci --no-audit --no-fund --prefer-offline --loglevel=error)
    fi
  done
fi

# 4) Codex CLI em ~/.local (sem sudo); CODEX_HOME separado, login depois (device auth)
if [ "$CODEX" = 1 ]; then
  CODEX_HOME="${CODEX_HOME:-$HOME/.codex-odt}"
  mkdir -p "$HOME/.local" "$CODEX_HOME"
  if [ ! -x "$HOME/.local/bin/codex" ]; then
    log "instalando Codex CLI em ~/.local"
    npm install -g --prefix "$HOME/.local" --no-audit --no-fund --loglevel=error @openai/codex
  fi
  case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) log "adicione ao PATH: export PATH=\$HOME/.local/bin:\$PATH";; esac
  log "codex: $("$HOME/.local/bin/codex" --version 2>/dev/null || echo 'instalado, versao indisponivel')"
  log "login: CODEX_HOME=$CODEX_HOME codex login --device-auth (manual, nunca neste script)"
fi

# 5) smoke test: 1 arquivo pytest + build web
if [ "$SMOKE" = 1 ]; then
  T="${TREES[0]}"
  SMOKE_TEST="$(cd "$T" && ls tests/test_*.py 2>/dev/null | head -1 || true)"
  [ -n "$SMOKE_TEST" ] || falta "nenhum tests/test_*.py para o smoke"
  log "smoke pytest: $SMOKE_TEST"
  (cd "$T" && timeout 120 .venv/bin/python -m pytest -q -p no:cacheprovider "$SMOKE_TEST" | tail -1)
  if [ "$WEB" = 1 ] && [ -f "$T/web/package.json" ]; then
    log "smoke build web"
    (cd "$T/web" && npm run build --silent >/dev/null)
    log "build web ok"
  fi
fi
log "OK"
