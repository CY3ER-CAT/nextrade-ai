#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "== NEXTRADE AI setup =="

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required." >&2
  exit 1
fi
if ! command -v node >/dev/null 2>&1; then
  echo "node >= 20 is required." >&2
  exit 1
fi
if ! command -v ollama >/dev/null 2>&1; then
  echo "ollama is not installed. Install it from https://ollama.com and run: ollama pull qwen3.5:9b" >&2
fi

if [ ! -d .venv ]; then
  echo "-- creating virtualenv (.venv, system site packages)"
  python3 -m venv --system-site-packages .venv
fi

echo "-- installing backend dependencies"
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r backend/requirements.txt

echo "-- installing frontend dependencies"
(cd frontend && npm install)

mkdir -p data logs

if [ ! -f .env ]; then
  cat > .env <<'ENV'
# NEXTRADE AI local configuration. Every value below has an in-code default.
NEXTRADE_ENV=development
# NEXTRADE_DATABASE_URL=sqlite+aiosqlite:///./data/nextrade.db
# OLLAMA_URL=http://127.0.0.1:11434
# OLLAMA_MODEL=qwen3.5:9b
# OLLAMA_NUM_CTX=4096
# PAPER_INITIAL_BALANCE=100000
# PAPER_FEE_BPS=5
# PAPER_SLIPPAGE_BPS=2
# NEXTRADE_AUTO_SCAN=false
# NEXTRADE_WARM_ON_STARTUP=true
ENV
  echo "-- wrote .env (defaults, edit to override)"
fi

echo
echo "Setup complete."
echo "Start everything with: ./scripts/start.sh"
echo "Then open: http://127.0.0.1:5173/"
