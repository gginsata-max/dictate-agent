#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

if ! curl -sf http://127.0.0.1:8795/api/health >/dev/null 2>&1; then
  nohup ./scripts/start_server.sh >/tmp/dictate_agent_server.log 2>&1 &
  for _ in $(seq 1 30); do
    sleep 0.2
    if curl -sf http://127.0.0.1:8795/api/health >/dev/null 2>&1; then
      break
    fi
  done
fi

nohup ./scripts/run_popup.sh >/tmp/dictate_agent_popup.log 2>&1 &
echo "Dictate Agent başlatıldı. Web panel: http://127.0.0.1:8795"
