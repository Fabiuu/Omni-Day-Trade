#!/bin/bash
# Watchdog do orquestrador de sessoes Codex (idempotente).
# Roda no postStart do devcontainer e pode ser chamado a qualquer momento.
mkdir -p /workspaces/logs /workspaces/fila
if ! pgrep -f "while true; do bash /workspaces/orq.sh" >/dev/null 2>&1; then
  setsid bash -c 'while true; do bash /workspaces/orq.sh >> /workspaces/logs/orq.log 2>&1; sleep 60; done < /dev/null > /dev/null 2>&1' </dev/null >/dev/null 2>&1 &
fi
exit 0
