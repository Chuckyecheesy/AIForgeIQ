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
# The commit this export was built from. It is inlined into the bundle (so the
# running page knows its own build) and written to `/version.json` (so the edge
# can say which build it is serving). `frontend/components/BuildWatcher.tsx`
# reloads a stale tab when the two disagree, and `deploy_frontend.sh` waits for
# the edge to report this value (D-101).
BUILD_SHA="${BUILD_SHA:-$(git rev-parse HEAD 2>/dev/null || printf 'local')}"

# The browser's sign-in client is configured at build time too: `NEXT_PUBLIC_*`
# values are inlined into the bundle (`lib/supabase.ts`), and with them absent the
# page keeps the V0 demo surface — no provider, no sign-in — while an API on
# TENANCY_MODE=enforced answers 401 to every call. Nothing on the page explains
# that, so `REQUIRE_AUTH=1` (what CI sets) turns the omission into a build
# failure instead of a silent, signed-out deployment.
SUPABASE_URL="${NEXT_PUBLIC_SUPABASE_URL:-}"
SUPABASE_KEY="${NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY:-}"
if [[ "${REQUIRE_AUTH:-0}" == "1" ]]; then
  [[ -n "$SUPABASE_URL" ]] || { echo "refusing: NEXT_PUBLIC_SUPABASE_URL is required when REQUIRE_AUTH=1" >&2; exit 1; }
  [[ -n "$SUPABASE_KEY" ]] || { echo "refusing: NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY is required when REQUIRE_AUTH=1" >&2; exit 1; }
elif [[ -n "$SUPABASE_URL" && -z "$SUPABASE_KEY" ]] || [[ -z "$SUPABASE_URL" && -n "$SUPABASE_KEY" ]]; then
  echo "refusing: set both Supabase build variables or neither — half of a client is not a client" >&2
  exit 1
fi

printf 'building with NEXT_PUBLIC_API_BASE=%s, sign-in %s\n' "$API_BASE" \
  "$([[ -n "$SUPABASE_URL" && -n "$SUPABASE_KEY" ]] && echo configured || echo 'not configured (demo surface)')"
# Only variables that are actually set are exported. Passing empty strings
# would defeat `frontend/.env.local` for a local build, and CI's REQUIRE_AUTH
# guard is what makes their absence a failure there (a runner has no .env.local).
BUILD_ENV=(NEXT_PUBLIC_API_BASE="$API_BASE" NEXT_PUBLIC_BUILD_SHA="$BUILD_SHA")
[[ -n "$SUPABASE_URL" ]] && BUILD_ENV+=(NEXT_PUBLIC_SUPABASE_URL="$SUPABASE_URL")
[[ -n "$SUPABASE_KEY" ]] && BUILD_ENV+=(NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY="$SUPABASE_KEY")
(cd frontend && env "${BUILD_ENV[@]}" npm run build)

# Written after the build, before the zip: `frontend/out` is the artifact the
# deploy syncs. A tab compares this with the build inlined above.
printf '{"build": "%s", "built_at": "%s"}\n' \
  "$BUILD_SHA" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > frontend/out/version.json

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
printf 'build %s reported by /version.json\n' "$BUILD_SHA"
