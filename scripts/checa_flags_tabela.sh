#!/usr/bin/env bash
# scripts/checa_flags_tabela.sh - checagem UNICA da tabela de flags
# regra registrada: docs/FLAGS_OPT_IN.md e GERADA do
# codigo (scripts/inventario_flags.py, via git ls-files). Se a geracao
# divergir do arquivo commitado, FALHA - flag nova/movida exige regerar
# e commitar a tabela no mesmo commit. Usada pelo hook pre-commit
# (scripts/hooks/pre-commit) e pelo ci-dev (mesma chamada).
set -uo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  PY="$(command -v python3)"
fi

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT
"$PY" scripts/inventario_flags.py > "$TMP" || {
  echo "checa_flags_tabela: gerador falhou" >&2
  exit 1
}
if ! diff -q docs/FLAGS_OPT_IN.md "$TMP" >/dev/null; then
  echo "checa_flags_tabela: FALHA - docs/FLAGS_OPT_IN.md diverge da geracao do codigo." >&2
  echo "  corrija: $PY scripts/inventario_flags.py --out docs/FLAGS_OPT_IN.md && git add docs/FLAGS_OPT_IN.md" >&2
  diff docs/FLAGS_OPT_IN.md "$TMP" | head -20 >&2
  exit 1
fi
echo "checa_flags_tabela: OK (tabela em dia com o codigo)"
