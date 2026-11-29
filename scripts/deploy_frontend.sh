#!/usr/bin/env bash
# Deploy the static export (`frontend/out`) to S3 and invalidate CloudFront.
#
#   FRONTEND_BUCKET=aiforgeiq-web-029678959482 \
#   DISTRIBUTION_ID=E1234567890ABC \
#   scripts/deploy_frontend.sh
#
# Prerequisites, both console steps in specs/v1/lambda-s3-setup.md §7: the web
# bucket exists (private, OAC-backed), and the distribution's default behavior
# carries `scripts/cloudfront_passport_rewrite.js` at viewer request.
#
# Caching is split on purpose. `_next/static/*` is content-hashed, so it is
# uploaded immutable for a year. HTML and the route `.txt` payloads are
# revalidated on every load, which is what makes a redeploy visible without
# waiting out a TTL. `--delete` runs on the immutable pass only, so a deploy
# never leaves the site without its HTML.
#
#   DRY_RUN=1                  print what would change, skip the invalidation
#   EXPECTED_AWS_ACCOUNT=...   refuse the wrong account (D-089); defaults to the
#                              pilot account below
set -euo pipefail
cd "$(dirname "$0")/.."

OUT="frontend/out"
BUCKET="${FRONTEND_BUCKET:-}"
DISTRO="${DISTRIBUTION_ID:-}"
EXPECTED_ACCOUNT="${EXPECTED_AWS_ACCOUNT:-029678959482}"
DRY_RUN="${DRY_RUN:-0}"

die() {
  printf '%s\n' "$*" >&2
  exit 1
}

[[ -n "$BUCKET" ]] || die "FRONTEND_BUCKET is required, e.g. FRONTEND_BUCKET=aiforgeiq-web-029678959482"
[[ -n "$DISTRO" ]] || die "DISTRIBUTION_ID is required (CloudFront → Distributions → ID)"
[[ -f "$OUT/index.html" ]] || die "no $OUT/index.html — run: (cd frontend && npm run build)"

# D-089: a deploy runs as the account that owns the distribution, so the account
# is checked before anything is written rather than after the upload fails.
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
if [[ "$ACCOUNT" != "$EXPECTED_ACCOUNT" ]]; then
  die "refusing to deploy from account $ACCOUNT; expected $EXPECTED_ACCOUNT (override with EXPECTED_AWS_ACCOUNT)"
fi

DRY=""
if [[ "$DRY_RUN" == "1" ]]; then
  DRY="--dryrun"
fi

printf 'account %s → s3://%s, distribution %s\n' "$ACCOUNT" "$BUCKET" "$DISTRO"

# 1. Everything, with --delete, under the immutable TTL.
aws s3 sync "$OUT" "s3://$BUCKET" --delete \
  --cache-control "public,max-age=31536000,immutable" $DRY

# 2. HTML and the route payloads re-uploaded with revalidation. No --delete:
#    this pass only updates metadata on keys that already exist.
aws s3 cp "$OUT" "s3://$BUCKET" --recursive \
  --cache-control "public,max-age=0,must-revalidate" \
  --exclude "*" --include "*.html" --include "*.txt" --include "version.json" $DRY

if [[ "$DRY_RUN" == "1" ]]; then
  printf 'dry run: no objects uploaded, no invalidation issued\n'
  exit 0
fi

INVALIDATION="$(aws cloudfront create-invalidation \
  --distribution-id "$DISTRO" --paths "/*" \
  --query 'Invalidation.Id' --output text)"
printf 'invalidation %s issued for /*\n' "$INVALIDATION"

DOMAIN="$(aws cloudfront get-distribution --id "$DISTRO" \
  --query 'Distribution.DomainName' --output text)"
printf 'live at  https://%s/\n' "$DOMAIN"

# The deployment URL must recognise this build — not keep serving the previous
# export while the invalidation settles. `/version.json` is written by
# `scripts/build_frontend.sh` and revalidated on every request, so this is the
# same fact a stale tab checks before it reloads (D-101). A deploy that cannot
# converge fails here instead of looking successful.
if [[ -n "${BUILD_SHA:-}" && "$DRY_RUN" != "1" ]]; then
  printf 'waiting for the edge to report build %s\n' "$BUILD_SHA"
  SEEN=""
  for attempt in $(seq 1 12); do
    SEEN="$(curl -sS "https://$DOMAIN/version.json?ts=$(date +%s)" 2>/dev/null || true)"
    if printf '%s' "$SEEN" | grep -Fq "\"build\": \"$BUILD_SHA\""; then
      printf 'edge is serving build %s (after %ss)\n' "$BUILD_SHA" "$((attempt * 5))"
      break
    fi
    sleep 5
  done
  if ! printf '%s' "$SEEN" | grep -Fq "\"build\": \"$BUILD_SHA\""; then
    printf 'refusing: the edge never served build %s; last /version.json: %s\n' \
      "$BUILD_SHA" "${SEEN:-<no response>}" >&2
    exit 1
  fi
fi

printf 'check:   curl -s -o /dev/null -w "%%{http_code}\\n" https://%s/api/health\n' "$DOMAIN"
