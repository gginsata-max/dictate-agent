#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

if .venv/bin/python -c "import kivy" >/dev/null 2>&1; then
  PY=".venv/bin/python"
elif /usr/bin/python3 -c "import kivy, httpx, websockets" >/dev/null 2>&1; then
  PY="/usr/bin/python3"
else
  echo "Hata: Kivy kurulu Python yorumlayıcısı bulunamadı." >&2
  exit 1
fi

exec "$PY" ui/popup_app.py "$@"
