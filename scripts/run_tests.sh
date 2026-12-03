#!/usr/bin/env bash
# scripts/run_tests.sh - UNICO caminho autorizado para rodar testes do Omni Day Trade.
#
# Regras duras:
#   - flock: apenas UMA suite por vez neste checkout (segunda tentativa sai 75).
#   - setsid: a suite roda em grupo de processo proprio (kill nao vaza para o chamador).
#   - timeout --kill-after: cap de tempo com SIGKILL de garantia.
#   - f9v (decisão registrada): suite com pytest -n auto (xdist) por
#     padrao + PYTHONHASHSEED=0 fixo (scripts/run_tests.py); o guard
#     segue bloqueando -n de fora; RUN_TESTS_SERIAL=1 forca serial.
#     UMA suite por vez (flock) - xdist e processos DENTRO da suite.
#   - exit code gravado em arquivo: ops/test-runs/exit_code.txt (escrita atomica).
#   - o executor python tem guard __main__ (scripts/run_tests.py).
#
# Uso:
#   bash scripts/run_tests.sh                 # suite completa (pytest -q)
#   bash scripts/run_tests.sh tests/test_x.py # subconjunto
# Env:
#   RUN_TESTS_TIMEOUT  cap em segundos (default 1800)
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

LOCK_FILE="$REPO_ROOT/ops/test-runs/.run_tests.lock"
mkdir -p "$REPO_ROOT/ops/test-runs"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "run_tests: outra suite ja esta em execucao neste checkout (lock: $LOCK_FILE)" >&2
  exit 75
fi

if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  PY="$(command -v python3)"
fi

TIMEOUT_S="${RUN_TESTS_TIMEOUT:-1800}"

if [ "$#" -eq 0 ]; then
  set -- -q
fi

# v22m2e-processo (decisão registrada): antes de lancar, aborta se ja
# existir pytest vivo DESTE checkout (suite fantasma de run anterior
# fica fora do flock porque o setsid a desacopla do wrapper).
if pgrep -f "$REPO_ROOT/.*pytest" >/dev/null 2>&1; then
  echo "run_tests: pytest vivo deste checkout ($REPO_ROOT); abortando." >&2
  echo "run_tests: encerre o grupo inteiro com: kill -- -PGID" >&2
  exit 76
fi

# Grupo de processo proprio (setsid) e kill do GRUPO inteiro ao
# estourar o timeout: o timeout so sinaliza o filho direto, entao o
# pytest sobrevivia como fantasma (suites 20:49). kill -- -PGID derruba
# timeout + run_tests.py + pytest de uma vez.
setsid timeout --kill-after=30 "$TIMEOUT_S" "$PY" scripts/run_tests.py "$@" &
CHILD=$!
wait "$CHILD"
code=$?
if [ "$code" -eq 124 ] || [ "$code" -eq 137 ]; then
  kill -- -"$CHILD" 2>/dev/null || true
  sleep 1
  kill -9 -- -"$CHILD" 2>/dev/null || true
fi
echo "run_tests: exit_code=$code (arquivo: ops/test-runs/exit_code.txt, log: ops/test-runs/pytest-last.log)"
exit "$code"
