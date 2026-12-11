#!/usr/bin/env bash
# v22x36g (decisão registrada): recria o ambiente de dev local NUM comando:
# clone da branch task/, CPython 3.13 (via uv), venv com as deps do
# repo + pytest-timeout, e o binario do gitleaks.
# SEM segredo aqui: a credencial do GitHub vem do GIT_ASKPASS ja
# configurado pelo operador (token fica no cofre, nunca neste script).
# Uso: scripts/bootstrap_dev.sh [dir_clone] [branch]
#   Env opcionais: VENV_DIR (default /tmp/venv313), GITLEAKS_BIN
#   (default /tmp/gitleaks), UV_DIR (default $HOME/.local/bin).
set -euo pipefail

DIR="${1:-/tmp/omni-v22x36}"
BRANCH="${2:-task/wip-v22x36b}"
VENV="${VENV_DIR:-/tmp/venv313}"
GLEAKS="${GITLEAKS_BIN:-/tmp/gitleaks}"
UV_DIR="${UV_DIR:-$HOME/.local/bin}"

if command -v python3 >/dev/null 2>&1 && ! python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))'; then
  echo 'Aviso: o Python 3 do sistema nao e 3.13; o bootstrap nao vai usa-lo. Use a venv criada com uv.' >&2
fi

# 1) clone + branch (idempotente)
if [ ! -d "$DIR/.git" ]; then
  git clone "https://github.com/Fabiuu/Omni-Day-Trade.git" "$DIR"
fi
cd "$DIR"
git fetch --all --prune
git checkout "$BRANCH"
git pull --ff-only origin "$BRANCH"

# 1.5) git rerere (T5): reaplica resolucoes ja feitas em conflitos
# repetidos (docs gerados: docs/INVENTARIO_MODULOS.md, docs/FLAGS_OPT_IN.md).
# autoupdate=false DE PROPOSITO: o rerere vale pro repo INTEIRO, nao so
# pros docs gerados; com autoupdate=true, num conflito repetido em codigo
# do motor (dinheiro) ele reaplicaria uma resolucao velha e ja botaria no
# stage, calado, sem revisao humana. Com false, a resolucao e reaplicada
# na arvore, mas o arquivo continua unmerged ate um `git add` explicito.
# Idempotente.
git config rerere.enabled true
git config rerere.autoupdate false

# 2) uv + CPython 3.13 (websockets 17.4 / pandas-ta exigem >= 3.12;
#    o python3 do sistema pode ser mais velho e nao serve)
if [ ! -x "$UV_DIR/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$UV_DIR" sh
fi
"$UV_DIR/uv" python install 3.13
if [ -x "$VENV/bin/python" ] && ! "$VENV/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))'; then
  echo 'Venv antiga em VENV_DIR: esperado Python 3.13. Preserve-a e selecione um diretorio novo.' >&2
  exit 1
fi
if [ ! -x "$VENV/bin/python" ]; then
  "$UV_DIR/uv" venv "$VENV" --python 3.13 --seed
fi

# 3) deps. A ordem importa: o pin do aceite1 vem depois do requirements
#    principal (o conflito idna do ccxt fica so como aviso); o dev vem
#    por ultimo. pytest-timeout e exigido pelo conftest (timeout_method)
#    mas nao esta pinado nos requirements.
"$VENV/bin/pip" install -q -r requirements.txt
"$VENV/bin/pip" install -q -r requirements-aceite1.txt
"$VENV/bin/pip" install -q -r requirements-dev.txt pytest-timeout

# 4) gitleaks (binario unico em /tmp)
if [ ! -x "$GLEAKS" ]; then
  mkdir -p "$(dirname "$GLEAKS")"
  curl -sL -o /tmp/gitleaks-bin.tar.gz "https://github.com/gitleaks/gitleaks/releases/download/v8.24.3/gitleaks_8.24.3_linux_x64.tar.gz"
  tar -xzf /tmp/gitleaks-bin.tar.gz -C "$(dirname "$GLEAKS")" gitleaks
  chmod +x "$GLEAKS"
  rm -f /tmp/gitleaks-bin.tar.gz
fi

echo "bootstrap OK: dir=$DIR branch=$BRANCH venv=$VENV gitleaks=$GLEAKS"
"$VENV/bin/python" --version
"$GLEAKS" version

# 5) venv persistente do codespace (01/12): o python3 do codespace BLOQUEIA
#    "pip install --user" (user site-packages desabilitado). Mantem o
#    caminho historico por compatibilidade, mas exige CPython 3.13 e
#    reinstala os requisitos pinados mesmo se pytest ja existir.
VENV_CS="${VENV_CS_DIR:-$HOME/venv312}"
if [ -x "$VENV_CS/bin/python" ] && ! "$VENV_CS/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))'; then
  echo 'Venv antiga em VENV_CS_DIR: esperado Python 3.13. Preserve-a e selecione um diretorio novo.' >&2
  exit 1
fi
if [ ! -x "$VENV_CS/bin/python" ]; then
  "$UV_DIR/uv" venv "$VENV_CS" --python 3.13 --seed
fi
"$VENV_CS/bin/python" -m pip install -q -r requirements-dev.txt


# 6) pre-commit (01/12): regenera docs/INVENTARIO_MODULOS.md a cada commit
#    que toca .py, pra o guard do CI nao travar PR por inventario velho.
if [ -x "$VENV_CS/bin/pip" ] && [ ! -x "$VENV_CS/bin/pre-commit" ]; then
  "$VENV_CS/bin/pip" install -q pre-commit
fi
if [ -x "$VENV_CS/bin/pre-commit" ] && [ -d "$DIR/.git" ]; then
  (cd "$DIR" && "$VENV_CS/bin/pre-commit" install -q || true)
fi
