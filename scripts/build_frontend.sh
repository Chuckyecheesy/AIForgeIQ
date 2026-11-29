#!/usr/bin/env bash
# Build the static export for a deployment, and the zip CloudShell syncs from.
#
# `npm run build` on a workstation bakes whatever `NEXT_PUBLIC_*` values the
# local `.env.local` carries. Next gives `.env.local` precedence over
# `.env.production`, so a build meant for the distribution inherited
# `NEXT_PUBLIC_API_BASE=http://localhost:8000`. Served from
# `https://<distribution>/`, that is a mixed-content request to the viewer's own
# machine: it never reaches the API, and every panel renders "Failed to fetch"
# (D-093).
#
# This builds with a same-origin API base — `"/"`, which `lib/api.ts` strips to
# `""` so fetches go to `/api/...` on the page's own origin — then asserts that
# no localhost URL survived into the output and writes the deployable zip.
#
#   scripts/build_frontend.sh                 # → ~/Downloads/frontend-out.zip
#   NEXT_PUBLIC_API_BASE=https://api... x     # only if the API is on another origin
set -euo pipefail
cd "$(dirname "$0")/.."

API_BASE="${NEXT_PUBLIC_API_BASE-/}"
ZIP="${ZIP:-$HOME/Downloads/frontend-out.zip}"

printf 'building with NEXT_PUBLIC_API_BASE=%s\n' "$API_BASE"
(cd frontend && NEXT_PUBLIC_API_BASE="$API_BASE" npm run build)

if grep -rIl "localhost:8000" frontend/out >/dev/null 2>&1; then
  printf 'refusing: the export still calls http://localhost:8000 (D-093)\n' >&2
  grep -rIl "localhost:8000" frontend/out >&2
  exit 1
fi

# A CI runner has no ~/Downloads, and `zip` fails if the directory is absent.
mkdir -p "$(dirname "$ZIP")"
rm -f "$ZIP"
# Entries keep the `frontend/out/...` prefix: the CloudShell sync step unzips the
# archive and copies `frontend/out/` to the bucket, which is what §7 documents.
zip -qr "$ZIP" frontend/out

printf 'wrote %s — %s files, %s\n' \
  "$ZIP" "$(find frontend/out -type f | wc -l | tr -d ' ')" "$(du -h "$ZIP" | cut -f1)"
printf 'no localhost API base in the export\n'
