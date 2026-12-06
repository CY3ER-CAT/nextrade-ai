#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BACKEND_HOST="127.0.0.1"
BACKEND_PORT="8000"
FRONTEND_PORT="5173"
mkdir -p data logs

if [ ! -x .venv/bin/python ]; then
  echo ".venv is missing. Run ./scripts/setup.sh first." >&2
  exit 1
fi
if [ ! -d frontend/node_modules ]; then
  echo "frontend/node_modules is missing. Run ./scripts/setup.sh first." >&2
  exit 1
fi

# --- Ollama ---------------------------------------------------------------
if ! curl -fsS "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
  echo "-- Ollama is not responding. Starting 'ollama serve' in the background."
  (nohup ollama serve > logs/ollama.out 2>&1 & echo $! > logs/ollama.pid) || true
  for _ in $(seq 1 20); do
    if curl -fsS "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then break; fi
    sleep 0.5
  done
fi

if ! curl -fsS "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
  echo "!! Ollama is still unavailable. Analysis features will report the model as offline." >&2
else
  if ! curl -fsS "http://127.0.0.1:11434/api/tags" | grep -q "qwen3.5:9b"; then
    echo "!! qwen3.5:9b is not installed. Run: ollama pull qwen3.5:9b" >&2
  fi
fi

# --- Backend --------------------------------------------------------------
backend_up() {
  curl -fsS "http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1/health" >/dev/null 2>&1
}

if backend_up; then
  echo "-- backend already responding on ${BACKEND_HOST}:${BACKEND_PORT}"
else
  echo "-- starting backend on ${BACKEND_HOST}:${BACKEND_PORT}"
  (
    cd backend
    PYTHONPATH=. nohup ../.venv/bin/python -m uvicorn app.main:app \
      --host "$BACKEND_HOST" --port "$BACKEND_PORT" \
      > ../logs/uvicorn.out 2>&1 &
    echo $! > ../logs/uvicorn.pid
  )
  for _ in $(seq 1 60); do
    if backend_up; then break; fi
    sleep 0.5
  done
  if ! backend_up; then
    echo "!! backend failed to start. See logs/uvicorn.out" >&2
    tail -20 logs/uvicorn.out >&2 || true
    exit 1
  fi
fi

# --- Frontend -------------------------------------------------------------
frontend_up() {
  curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/" >/dev/null 2>&1
}

if frontend_up; then
  echo "-- frontend already responding on http://127.0.0.1:${FRONTEND_PORT}/"
else
  echo "-- starting frontend on http://127.0.0.1:${FRONTEND_PORT}/"
  (
    cd frontend
    nohup npm run dev -- --host 127.0.0.1 --port "$FRONTEND_PORT" \
      > ../logs/vite.out 2>&1 &
    echo $! > ../logs/vite.pid
  )
  for _ in $(seq 1 60); do
    if frontend_up; then break; fi
    sleep 0.5
  done
  if ! frontend_up; then
    echo "!! frontend failed to start. See logs/vite.out" >&2
    tail -20 logs/vite.out >&2 || true
    exit 1
  fi
fi

echo
echo "NEXTRADE AI is running"
echo "  Dashboard : http://127.0.0.1:${FRONTEND_PORT}/"
echo "  API docs  : http://${BACKEND_HOST}:${BACKEND_PORT}/docs"
echo "  Health    : http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1/health"
echo "  Logs      : logs/uvicorn.out , logs/vite.out"
echo "Stop with   : ./scripts/stop.sh"
