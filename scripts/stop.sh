#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

stop_pid() {
  local name="$1"
  local pidfile="$2"
  if [ ! -f "$pidfile" ]; then
    return 0
  fi
  local pid
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [ -z "$pid" ]; then
    rm -f "$pidfile"
    return 0
  fi
  if kill -0 "$pid" >/dev/null 2>&1; then
    echo "-- stopping $name (pid $pid)"
    kill "$pid" >/dev/null 2>&1 || true
    for _ in $(seq 1 20); do
      if ! kill -0 "$pid" >/dev/null 2>&1; then break; fi
      sleep 0.25
    done
    if kill -0 "$pid" >/dev/null 2>&1; then
      kill -9 "$pid" >/dev/null 2>&1 || true
    fi
  fi
  rm -f "$pidfile"
}

stop_pid "frontend" logs/vite.pid
stop_pid "backend" logs/uvicorn.pid

# If the app was launched outside these scripts, stop the known local processes
# only when they clearly belong to this project.
if pgrep -f "nextrade-ai/frontend/node_modules/.bin/vite" >/dev/null 2>&1; then
  echo "-- stopping leftover project Vite process"
  pkill -f "nextrade-ai/frontend/node_modules/.bin/vite" || true
fi
if pgrep -f "uvicorn app.main:app" >/dev/null 2>&1; then
  echo "-- stopping leftover project uvicorn process"
  pkill -f "uvicorn app.main:app" || true
fi

echo "NEXTRADE AI stopped."
