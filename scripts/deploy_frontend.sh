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
  --exclude "*" --include "*.html" --include "*.txt" $DRY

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
printf 'check:   curl -s -o /dev/null -w "%%{http_code}\\n" https://%s/api/health\n' "$DOMAIN"
