#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/backend"

if [ ! -x ../.venv/bin/python ]; then
  echo ".venv is missing. Run ./scripts/setup.sh first." >&2
  exit 1
fi

echo "== backend tests =="
PYTHONPATH=. ../.venv/bin/python -m pytest -q

echo
echo "== frontend tests + typecheck + production build =="
cd ../frontend
npm test
npm run build
