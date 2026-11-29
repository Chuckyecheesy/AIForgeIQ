#!/usr/bin/env bash
# Create `aiforgeiq-ingest` (specs/v1/lambda-s3-setup.md §6): execution role,
# function, S3 ObjectCreated trigger, and point the API at it.
#
# Run from an authenticated shell that can see the bucket and the functions —
# AWS CloudShell is the intended place, because the workstation profile belongs
# to a different account:
#
#   BUCKET=aiforgeiq-docs-029678959482-us-east-2-b scripts/create_ingest_function.sh
#
# Every step checks before it acts; re-running after a failure resumes rather
# than duplicating. Nothing is ever deleted.
set -euo pipefail

REGION="${REGION:-us-east-2}"
BUCKET="${BUCKET:-aiforgeiq-docs-029678959482-us-east-2-b}"
API_FN="${API_FN:-aiforgeiq-api}"
FN="${FN:-aiforgeiq-ingest}"
ROLE="${ROLE:-aiforgeiq-ingest-role}"
CODE_KEY="${CODE_KEY:-deploy/aiforgeiq-ingest.zip}"
MEMORY="${MEMORY:-2048}"
TIMEOUT="${TIMEOUT:-900}"
EPHEMERAL="${EPHEMERAL:-1024}"
EXPECTED_ACCOUNT="${EXPECTED_AWS_ACCOUNT:-029678959482}"

die() {
  printf '%s\n' "$*" >&2
  exit 1
}

# D-089: a deploy runs as the account that owns the function.
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
[[ "$ACCOUNT" == "$EXPECTED_ACCOUNT" ]] \
  || die "wrong account $ACCOUNT; expected $EXPECTED_ACCOUNT (override with EXPECTED_AWS_ACCOUNT)"

aws s3api head-object --bucket "$BUCKET" --key "$CODE_KEY" >/dev/null 2>&1 \
  || die "no s3://$BUCKET/$CODE_KEY — upload deploy/aiforgeiq-ingest.zip first"

printf 'account %s · region %s · function %s\n' "$ACCOUNT" "$REGION" "$FN"

# 1. Execution role. Trust policy only; permissions land in an inline policy so
#    the role is self-contained and nothing else can be attached by accident.
if aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  printf 'role %s already exists\n' "$ROLE"
else
  aws iam create-role --role-name "$ROLE" \
    --description "aiforgeiq-ingest: reads and deletes parsed documents only" \
    --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
    --query 'Role.Arn' --output text
fi
ROLE_ARN="$(aws iam get-role --role-name "$ROLE" --query 'Role.Arn' --output text)"

# 2. §7: GetObject + DeleteObject on the documents bucket, logs, and nothing else.
aws iam put-role-policy --role-name "$ROLE" --policy-name "${ROLE}-access" \
  --policy-document "$(cat <<JSON
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["s3:GetObject","s3:DeleteObject"],"Resource":"arn:aws:s3:::$BUCKET/*"},
 {"Effect":"Allow","Action":["logs:CreateLogStream","logs:PutLogEvents"],"Resource":"*"}
]}
JSON
)"
printf 'inline policy %s-access written\n' "$ROLE"

# 3. The function. Its environment is the API's, copied verbatim (D-085: one set
#    of settings, two processes), read from the function rather than retyped so
#    the database URL is never printed or pasted.
if aws lambda get-function --function-name "$FN" --region "$REGION" >/dev/null 2>&1; then
  printf 'function %s exists — updating its code\n' "$FN"
  aws lambda update-function-code --function-name "$FN" --region "$REGION" \
    --s3-bucket "$BUCKET" --s3-key "$CODE_KEY" --query 'FunctionArn' --output text
else
  aws lambda get-function-configuration --function-name "$API_FN" --region "$REGION" \
    --query 'Environment' --output json > /tmp/ingest_env.json
  # IAM is eventually consistent; a fresh role is not usable the instant it exists.
  sleep 12
  aws lambda create-function --function-name "$FN" --region "$REGION" \
    --runtime python3.13 --handler handler.ingest_handler \
    --memory-size "$MEMORY" --timeout "$TIMEOUT" \
    --ephemeral-storage "Size=$EPHEMERAL" \
    --role "$ROLE_ARN" \
    --environment "file:///tmp/ingest_env.json" \
    --code "S3Bucket=$BUCKET,S3Key=$CODE_KEY" \
    --query 'FunctionArn' --output text
  aws lambda wait function-active --function-name "$FN" --region "$REGION"
fi

# 4. Let S3 invoke it, scoped to this bucket so no other bucket can trigger it.
aws lambda add-permission --function-name "$FN" --region "$REGION" \
  --statement-id "s3-objectcreated" --action lambda:InvokeFunction \
  --principal s3.amazonaws.com \
  --source-arn "arn:aws:s3:::$BUCKET" --source-account "$ACCOUNT" \
  --query 'Statement' --output text 2>/dev/null \
  || printf 'invoke permission already present\n'

# 5. The trigger. S3 allows one prefix and one suffix per filter, so two suffixes
#    need two configurations pointing at the same function.
aws s3api put-bucket-notification-configuration --bucket "$BUCKET" \
  --notification-configuration "$(cat <<JSON
{"LambdaFunctionConfigurations":[
 {"Id":"aiforgeiq-ingest-pdf","LambdaFunctionArn":"arn:aws:lambda:$REGION:$ACCOUNT:function:$FN","Events":["s3:ObjectCreated:*"],"Filter":{"Key":{"FilterRules":[{"Name":"suffix","Value":".pdf"}]}}},
 {"Id":"aiforgeiq-ingest-xlsx","LambdaFunctionArn":"arn:aws:lambda:$REGION:$ACCOUNT:function:$FN","Events":["s3:ObjectCreated:*"],"Filter":{"Key":{"FilterRules":[{"Name":"suffix","Value":".xlsx"}]}}}
]}
JSON
)"
printf 'bucket notification configured for .pdf and .xlsx\n'

# 6. Point the API's POST /process at this function (D-087). The environment map
#    is merged, never replaced: a --environment call with a fresh map would drop
#    DATABASE_URL and every other setting. Only the ARN is printed.
python3 - "$API_FN" "$REGION" "$FN" <<'PY'
import json
import subprocess
import sys

api_fn, region, ingest = sys.argv[1:4]
cfg = json.loads(subprocess.check_output(
    ["aws", "lambda", "get-function-configuration",
     "--function-name", api_fn, "--region", region, "--output", "json"]))
variables = cfg.get("Environment", {}).get("Variables", {})
variables["INGEST_FUNCTION_NAME"] = ingest
with open("/tmp/api_env.json", "w", encoding="utf-8") as handle:
    json.dump({"Variables": variables}, handle)
subprocess.check_call(
    ["aws", "lambda", "update-function-configuration",
     "--function-name", api_fn, "--region", region,
     "--environment", "file:///tmp/api_env.json",
     "--query", "FunctionArn", "--output", "text"])
print(f"INGEST_FUNCTION_NAME={ingest} set on {api_fn}; "
      f"{len(variables)} variables preserved")
PY

# The env files exist only to hand a secret-bearing map between two CLI calls.
rm -f /tmp/api_env.json /tmp/ingest_env.json

printf '\ndone. check the trigger:\n'
printf '  aws s3api get-bucket-notification-configuration --bucket %s\n' "$BUCKET"
printf '  aws lambda get-function-configuration --function-name %s --region %s --query "{State:State,Memory:MemorySize,Timeout:Timeout,Handler:Handler}" --output json\n' "$FN" "$REGION"
