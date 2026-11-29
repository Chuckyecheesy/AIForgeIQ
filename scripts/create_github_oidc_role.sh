#!/usr/bin/env bash
# Create the IAM role GitHub Actions assumes to deploy (no long-lived keys).
#
# Run once, in a shell authenticated to the AWS account that owns the stack
# (CloudShell is the intended place, D-089):
#
#   REPO=Chuckyecheesy/AIForgeIQ \
#   WEB_BUCKET=aiforgeiq-web-029678959482-us-east-2 \
#   DOCS_BUCKET=aiforgeiq-docs-029678959482-us-east-2-b \
#   DISTRIBUTION_ID=E3ABP4O0N5AJYH \
#   bash create_github_oidc_role.sh
#
# It prints the role ARN — the single value that goes into the repository as the
# `AWS_ROLE_ARN` secret. Everything else the workflow needs is a repository
# *variable* (non-secret), listed at the end.
#
# The trust policy is narrow on purpose: only this repository, only `main`, only
# the Actions token audience. A stolen token from a fork or a branch assumes
# nothing.
set -euo pipefail

REPO="${REPO:-Chuckyecheesy/AIForgeIQ}"
ROLE="${ROLE:-aiforgeiq-github-deploy}"
BRANCH="${BRANCH:-main}"
WEB_BUCKET="${WEB_BUCKET:-aiforgeiq-web-029678959482-us-east-2}"
DOCS_BUCKET="${DOCS_BUCKET:-aiforgeiq-docs-029678959482-us-east-2-b}"
DISTRIBUTION_ID="${DISTRIBUTION_ID:-}"
API_FUNCTION="${API_FUNCTION:-aiforgeiq-api}"
INGEST_FUNCTION="${INGEST_FUNCTION:-aiforgeiq-ingest}"
EXPECTED_ACCOUNT="${EXPECTED_AWS_ACCOUNT:-029678959482}"
OIDC_HOST="token.actions.githubusercontent.com"
# GitHub appends immutable numeric ids to the `sub` claim —
# `repo:owner@1234/repo@5678:ref:refs/heads/main` — so a trust policy that
# matches only the name form can never match, which reads as "Not authorized to
# perform sts:AssumeRoleWithWebIdentity" with a trust policy that looks perfect.
# Set these to pin the exact ids; without them the policy trusts any id under
# this repository's name, which no other owner can hold.
OWNER_ID="${OWNER_ID:-}"
REPO_ID="${REPO_ID:-}"
OWNER_NAME="${REPO%%/*}"
REPO_NAME="${REPO##*/}"
if [[ -n "$OWNER_ID" && -n "$REPO_ID" ]]; then
  SUBJECTS="\"repo:$REPO:ref:refs/heads/$BRANCH\", \"repo:${OWNER_NAME}@${OWNER_ID}/${REPO_NAME}@${REPO_ID}:ref:refs/heads/${BRANCH}\""
else
  SUBJECTS="\"repo:$REPO:ref:refs/heads/$BRANCH\", \"repo:${OWNER_NAME}@*/${REPO_NAME}@*:ref:refs/heads/${BRANCH}\""
  printf 'note: OWNER_ID/REPO_ID unset, so the trust accepts any id under %s/%s.\n' "$OWNER_NAME" "$REPO_NAME"
  printf '      pin them with: gh api repos/%s --jq %s\n' "$REPO" "'.id, .owner.id'"
fi

die() {
  printf '%s\n' "$*" >&2
  exit 1
}

[[ -n "$DISTRIBUTION_ID" ]] || die "DISTRIBUTION_ID is required (CloudFront → distribution id)"

ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
[[ "$ACCOUNT" == "$EXPECTED_ACCOUNT" ]] \
  || die "wrong account $ACCOUNT; expected $EXPECTED_ACCOUNT (override with EXPECTED_AWS_ACCOUNT)"

# 1. The OIDC provider is account-wide; reuse it if it already exists.
PROVIDER_ARN="$(aws iam list-open-id-connect-providers \
  --query "OpenIDConnectProviderList[?contains(Arn, '$OIDC_HOST')].Arn | [0]" --output text)"
if [[ -z "$PROVIDER_ARN" || "$PROVIDER_ARN" == "None" ]]; then
  PROVIDER_ARN="$(aws iam create-open-id-connect-provider \
    --url "https://$OIDC_HOST" \
    --client-id-list sts.amazonaws.com \
    --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 \
    --query 'OpenIDConnectProviderArn' --output text)"
  printf 'created OIDC provider %s\n' "$PROVIDER_ARN"
else
  printf 'reusing OIDC provider %s\n' "$PROVIDER_ARN"
fi

# 2. Trust: this repo, this branch, this audience. Nothing wider.
aws iam create-role --role-name "$ROLE" \
  --description "GitHub Actions CD for $REPO ($BRANCH)" \
  --assume-role-policy-document "$(cat <<JSON
{"Version":"2012-10-17","Statement":[{
  "Effect":"Allow",
  "Principal":{"Federated":"$PROVIDER_ARN"},
  "Action":"sts:AssumeRoleWithWebIdentity",
  "Condition":{
    "StringEquals":{
      "token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
      "token.actions.githubusercontent.com:sub":[$SUBJECTS]
    }
  }
}]}
JSON
)" --query 'Role.Arn' --output text 2>/dev/null \
  || aws iam get-role --role-name "$ROLE" --query 'Role.Arn' --output text

# 3. Permissions: exactly what the three scripts call, nothing more.
#    `s3:GetObject` on the deploy prefix is not for the workflow's own upload:
#    `lambda update-function-code --s3-bucket` validates the *caller's* read
#    access to the object it is told to load, and denies with an S3 AccessDenied
#    that names the zip rather than the missing permission.
aws iam put-role-policy --role-name "$ROLE" --policy-name "${ROLE}-access" \
  --policy-document "$(cat <<JSON
{"Version":"2012-10-17","Statement":[
 {"Sid":"SyncWebBucket","Effect":"Allow",
  "Action":["s3:ListBucket","s3:GetBucketLocation"],
  "Resource":"arn:aws:s3:::$WEB_BUCKET"},
 {"Sid":"WriteWebObjects","Effect":"Allow",
  "Action":["s3:GetObject","s3:PutObject","s3:DeleteObject"],
  "Resource":"arn:aws:s3:::$WEB_BUCKET/*"},
 {"Sid":"UploadPackages","Effect":"Allow",
  "Action":["s3:PutObject","s3:GetObject"],
  "Resource":"arn:aws:s3:::$DOCS_BUCKET/deploy/*"},
 {"Sid":"InvalidateDistribution","Effect":"Allow",
  "Action":["cloudfront:CreateInvalidation","cloudfront:GetInvalidation","cloudfront:GetDistribution"],
  "Resource":"arn:aws:cloudfront::$ACCOUNT:distribution/$DISTRIBUTION_ID"},
 {"Sid":"UpdateFunctions","Effect":"Allow",
  "Action":["lambda:GetFunction","lambda:GetFunctionConfiguration","lambda:UpdateFunctionCode",
            "lambda:PublishVersion","lambda:GetAlias","lambda:CreateAlias","lambda:UpdateAlias"],
  "Resource":[
    "arn:aws:lambda:*:$ACCOUNT:function:$API_FUNCTION",
    "arn:aws:lambda:*:$ACCOUNT:function:$API_FUNCTION:*",
    "arn:aws:lambda:*:$ACCOUNT:function:$INGEST_FUNCTION",
    "arn:aws:lambda:*:$ACCOUNT:function:$INGEST_FUNCTION:*"
  ]}
]}
JSON
)"

ROLE_ARN="$(aws iam get-role --role-name "$ROLE" --query 'Role.Arn' --output text)"

printf '\nrole ready: %s\n\n' "$ROLE_ARN"
cat <<TXT
Add to GitHub → Settings → Secrets and variables → Actions:

  secret  AWS_ROLE_ARN        $ROLE_ARN
  var     AWS_REGION          us-east-2
  var     DOCS_BUCKET         $DOCS_BUCKET
  var     FRONTEND_BUCKET     $WEB_BUCKET
  var     DISTRIBUTION_ID     $DISTRIBUTION_ID
  var     API_FUNCTION        $API_FUNCTION
  var     INGEST_FUNCTION     $INGEST_FUNCTION
  var     API_ALIAS           live   (optional; publish-version + atomic alias shift, D-101)
  var     DISTRIBUTION_DOMAIN dxxxxxxxxxxxxx.cloudfront.net  (no scheme; the smoke test's host)
  var     NEXT_PUBLIC_SUPABASE_URL                 https://<ref>.supabase.co
  var     NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY     <publishable key>  (inlined into the bundle)

Then run the "Deploy" workflow from main (Actions → Deploy → Run workflow).
No access key is created by this script, and none is needed.
TXT
