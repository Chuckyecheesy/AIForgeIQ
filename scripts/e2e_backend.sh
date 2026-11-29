#!/usr/bin/env bash
# Throwaway backend for the Playwright frontend E2E suite.
#
# Seeds a fresh tenant/product in a temporary SQLite database and serves the
# real FastAPI app on loopback. The project's data/ directory is never touched;
# the fixture documents are uploaded by the suite's global setup over HTTP.
set -euo pipefail

cd "$(dirname "$0")/.."

WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/aiforgeiq-e2e-db.XXXXXX")"
export DATABASE_PATH="$WORKDIR/db.sqlite"
export UPLOAD_DIR="$WORKDIR/uploads"
export PUBLIC_BASE_URL="http://127.0.0.1:${E2E_FRONTEND_PORT:-3100}"
export LLM_PROFILE="${LLM_PROFILE:-mock}"

# The suite is local by contract: a throwaway SQLite file, the demo tenant and no
# AWS account. A developer's `.env` may describe a deployment instead — Supabase
# with TENANCY_MODE=enforced, which builds the real token resolver and refuses the
# demo principal (every upload then answers 401), plus the documents bucket and
# the ingest function. An exported value outranks `.env`, so each one is blanked
# here rather than left to whatever the developer happens to have configured.
# DATABASE_URL needs no blanking: exporting DATABASE_PATH above already discards
# it (Settings._explicit_path_wins), so the run cannot reach the remote database.
export SUPABASE_URL=""
export TENANCY_MODE="demo"
export S3_BUCKET=""
export INGEST_FUNCTION_NAME=""

uv run --project backend python -m backend.seed

uv run --project backend uvicorn backend.app.main:app \
  --host 127.0.0.1 \
  --port "${E2E_BACKEND_PORT:-8100}" \
  --log-level warning &
SERVER_PID=$!

cleanup() {
  kill "$SERVER_PID" 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT INT TERM

wait "$SERVER_PID"
