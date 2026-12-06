#!/usr/bin/env bash
# scripts/hooks/instala-hooks.sh - instala o pre-commit do repo em
# .git/hooks (idempotente). Hook existente DIFERENTE e que nao e nosso
# (sem a marca "omni-hooks") e preservado em .bak-<ts> antes de instalar.
set -u
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FONTE="$REPO_ROOT/scripts/hooks/pre-commit"
ALVO="$REPO_ROOT/.git/hooks/pre-commit"
# worktree: .git e arquivo com gitdir; resolve o git-dir real
if [ ! -d "$REPO_ROOT/.git" ]; then
  GITDIR="$(sed 's/^gitdir: //' "$REPO_ROOT/.git")"
  ALVO="$GITDIR/hooks/pre-commit"
fi
mkdir -p "$(dirname "$ALVO")"
if [ -f "$ALVO" ]; then
  if cmp -s "$FONTE" "$ALVO"; then
    echo "instala-hooks: pre-commit ja instalado e identico (idempotente)"
    exit 0
  fi
  if ! grep -q 'omni-hooks' "$ALVO"; then
    BAK="$ALVO.bak-$(date +%Y%m%d%H%M%S)"
    mv "$ALVO" "$BAK"
    echo "instala-hooks: hook anterior preservado em $BAK"
  fi
fi
cp "$FONTE" "$ALVO"
chmod +x "$ALVO"
echo "instala-hooks: pre-commit instalado em $ALVO"

# T5: git rerere reaplica resolucoes ja feitas em conflitos repetidos
# (docs gerados: docs/INVENTARIO_MODULOS.md, docs/FLAGS_OPT_IN.md).
# autoupdate=false DE PROPOSITO: o rerere vale pro repo INTEIRO, nao so
# pros docs gerados; com autoupdate=true, num conflito repetido em codigo
# do motor (dinheiro) ele reaplicaria uma resolucao velha e ja botaria no
# stage, calado, sem revisao humana. Com false, a resolucao e reaplicada
# na arvore, mas o arquivo continua unmerged ate um `git add` explicito.
# Idempotente.
git -C "$REPO_ROOT" config rerere.enabled true
git -C "$REPO_ROOT" config rerere.autoupdate false
echo "instala-hooks: rerere ligado (rerere.enabled=true, rerere.autoupdate=false)"
