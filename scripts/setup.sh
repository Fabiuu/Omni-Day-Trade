#!/usr/bin/env bash
# Prepara o ambiente do motor. Uso: bash scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if command -v python3.12 >/dev/null 2>&1; then PY=python3.12;
elif command -v python3.13 >/dev/null 2>&1; then PY=python3.13;
else PY=python3; fi
echo "Usando $PY ($($PY --version))"
$PY -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt
mkdir -p data
[ -f .env ] || cp .env.example .env
echo "Ambiente pronto. Preencha o .env e rode: .venv/bin/pytest -q"
