#!/usr/bin/env bash
# scripts/run_guardas.sh - suite OFICIAL de guardas do Omni Day Trade.
#
# regra registrada: (registrada no Quadro):
#   1) A lista de guardas e gerada SEMPRE do manifesto oficial
#      tests/guardas.txt NO PROPRIO COMANDO. Nunca de lista salva,
#      split antigo ou copia em /tmp - lista velha fica para tras
#      quando o manifesto muda e ja escondeu regressao (guarda hotfix4,
#      30/11).
#   2) Piso de colecao VERSIONADO (tests/guardas_piso.txt): se o
#      pytest coletar MENOS testes que a ultima rodada verde, a suite
#      falha antes de rodar (teste sumido = regressao do manifesto,
#      nunca passa em silencio). CI (ci-dev) usa o mesmo piso.
#
# Uso:
#   bash scripts/run_guardas.sh              # confere piso + roda a suite
#   bash scripts/run_guardas.sh --grava-piso # roda; se VERDE, grava o
#                                            # novo piso (commitar o arquivo)
set -uo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

GUARDAS="$REPO_ROOT/tests/guardas.txt"
PISO_FILE="$REPO_ROOT/tests/guardas_piso.txt"
GRAVA_PISO=0
[ "${1:-}" = "--grava-piso" ] && GRAVA_PISO=1

if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  PY="$(command -v python3)"
fi

# (1) lista gerada na hora, do manifesto oficial
mapfile -t TESTES < "$GUARDAS"
echo "run_guardas: manifesto oficial $GUARDAS (${#TESTES[@]} arquivos), lista gerada no proprio comando"

# colecao (conta nodeids; qualquer erro de colecao aborta)
COLETA="$("$PY" -m pytest --collect-only -q "${TESTES[@]}" 2>&1)" || {
  echo "run_guardas: FALHA na colecao do manifesto oficial:" >&2
  echo "$COLETA" | tail -20 >&2
  exit 1
}
COLETADOS="$(printf '%s\n' "$COLETA" | grep -c '::')"
echo "run_guardas: $COLETADOS testes coletados"

# (2) piso versionado
if [ -f "$PISO_FILE" ]; then
  PISO="$(tr -d '[:space:]' < "$PISO_FILE")"
  if [ "$COLETADOS" -lt "$PISO" ]; then
    echo "run_guardas: FALHA - coletados ($COLETADOS) < piso da ultima rodada verde ($PISO)." >&2
    echo "run_guardas: teste sumiu do manifesto ou deixou de coletar; corrija ANTES de rodar." >&2
    exit 1
  fi
  echo "run_guardas: piso $PISO OK ($COLETADOS >= $PISO)"
else
  echo "run_guardas: AVISO - sem $PISO_FILE; rode com --grava-piso apos uma rodada verde" >&2
fi

# suite completa pelo caminho unico autorizado (flock + setsid + xdist)
bash scripts/run_tests.sh "${TESTES[@]}"
code=$?

if [ "$GRAVA_PISO" -eq 1 ] && [ "$code" -eq 0 ]; then
  printf '%s\n' "$COLETADOS" > "$PISO_FILE"
  echo "run_guardas: VERDE - piso atualizado para $COLETADOS em $PISO_FILE (commite o arquivo)"
fi
exit "$code"
