#!/bin/bash
# Orquestrador com politica de carga dinamica:
# lanca tarefas pendentes ate MAXPAR sessoes, MAS so se load1 < 3 e RAM livre > 20%.
FILA=/workspaces/fila
LOGS=/workspaces/logs
MAXPAR=$(cat /workspaces/maxpar 2>/dev/null || echo 6)
load1=$(awk '{print $1}' /proc/loadavg)
memavail=$(awk '/MemAvailable/{a=$2} /MemTotal/{t=$2} END{print int(a/t*100)}' /proc/meminfo)
running=$(ps -eo comm,args | awk '$1 == "fcc-codex" && /[f]cc-codex exec/ {n++} END {print n+0}')
if awk "BEGIN{exit !($load1 > 3 || $memavail < 20)}"; then
  echo "orq tick: SOBRECARGA load=$load1 mem_avail=${memavail}% running=$running - nao lanca nada"
  exit 0
fi
for p in $FILA/T*.prompt; do
  [ -e "$p" ] || continue
  id=$(basename "$p" .prompt)
  [ -f "$FILA/$id.done" ] && continue
  [ -f "$FILA/$id.running" ] && continue
  [ "$running" -ge "$MAXPAR" ] && break
  if grep -q "worktree /workspaces/omni-t" "$p"; then
    wt=/workspaces/omni-$(echo $id | tr 'A-Z' 'a-z')
  else
    wt=/workspaces/OmniDayT
  fi
  if [ "$wt" != "/workspaces/OmniDayT" ] && [ ! -d "$wt" ]; then
    (cd /workspaces/OmniDayT && git worktree add "$wt" -b "$(basename $wt)" 2>/dev/null; ln -sfn /workspaces/OmniDayT/.venv "$wt/.venv")
  fi
  touch "$FILA/$id.running"
  setsid -f bash -c "cd $wt && fcc-codex exec \"\$(cat $p)\" > $LOGS/$id.log 2>&1 < /dev/null"
  running=$((running+1))
  echo "orq tick: lancou $id em $wt (running=$running/$MAXPAR load=$load1 mem=${memavail}%)"
done
echo "orq tick: running=$running maxpar=$MAXPAR load=$load1 mem=${memavail}%"
