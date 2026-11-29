#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d frontend/node_modules ]; then
  (cd frontend && npm install)
fi

# The app never creates its schema; the chain does (D-059).
uv run --project backend alembic -c backend/alembic.ini upgrade head

uv run --project backend uvicorn backend.app.main:app --app-dir . --reload --port 8000 &
BACKEND_PID=$!

(cd frontend && npm run dev) &
FRONTEND_PID=$!

trap 'kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true' EXIT
wait
