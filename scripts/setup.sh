#!/usr/bin/env bash
# Prepara o ambiente do motor. Uso: bash scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v python3.13 >/dev/null 2>&1; then
  echo 'Python 3.13 necessario; use bash scripts/bootstrap_dev.sh ou instale CPython 3.13.' >&2
  exit 1
fi
if [ -x .venv/bin/python ] && ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))'; then
  echo 'A .venv existente nao usa Python 3.13. Preserve-a em outro caminho e rode o setup novamente.' >&2
  exit 1
fi
python3.13 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt
mkdir -p data
[ -f .env ] || cp .env.example .env
echo "Ambiente pronto. Preencha o .env e rode: .venv/bin/pytest -q"
