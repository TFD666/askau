#!/usr/bin/env bash
# AskAU one-command start (Linux/macOS)
set -euo pipefail
cd "$(dirname "$0")"
python3 -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)" || { echo "AskAU needs Python 3.11-3.13"; exit 1; }
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
[ -f .env ] && set -a && . ./.env && set +a
exec .venv/bin/uvicorn askau.api:app --host 127.0.0.1 --port 8000
