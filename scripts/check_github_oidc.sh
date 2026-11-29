#!/usr/bin/env bash
# Why can't GitHub assume the deploy role?
#
#   "Could not assume role with OIDC: The web identity token provided could not
#    be validated."
#
# That is always a claim/policy mismatch, never a permissions problem: AWS found
# the role and the provider, and then compared the token against the trust
# policy. Three things have to line up, and this script checks each one against
# what GitHub actually sends for a `workflow_dispatch` run on `main`:
#
#   provider Url        https://token.actions.githubusercontent.com  (no slash)
#   provider ClientID   sts.amazonaws.com
#   trust aud           sts.amazonaws.com
#   trust sub           repo:<owner>/<repo>:ref:refs/heads/main
#
# It prints only policy documents and ARNs — no credential is read or shown.
#
#   AWS_PROFILE=aiforgeiq bash scripts/check_github_oidc.sh
#   (or, in CloudShell, simply)  bash check_github_oidc.sh
set -euo pipefail

REPO="${REPO:-Chuckyecheesy/AIForgeIQ}"
BRANCH="${BRANCH:-main}"
ROLE="${ROLE:-aiforgeiq-github-deploy}"
EXPECTED_ACCOUNT="${EXPECTED_AWS_ACCOUNT:-029678959482}"
HOST="token.actions.githubusercontent.com"
WANT_SUB="repo:$REPO:ref:refs/heads/$BRANCH"

fail=0
ok() { printf '  PASS  %s\n' "$*"; }
bad() { printf '  FAIL  %s\n' "$*"; fail=1; }
fix() { printf '        fix: %s\n' "$*"; }

json() { python3 -c "import json,sys;print($1)"; }

ACCOUNT="$(aws sts get-caller-identity --query Account --output text 2>/dev/null || true)"
if [[ -z "$ACCOUNT" ]]; then
  cat >&2 <<'TXT'
No AWS credentials in this shell.
  local:      aws login --profile aiforgeiq    (then re-run with AWS_PROFILE=aiforgeiq)
  CloudShell: already authenticated — run this script there instead
TXT
  exit 2
fi
[[ "$ACCOUNT" == "$EXPECTED_ACCOUNT" ]] && ok "account $ACCOUNT" \
  || bad "account $ACCOUNT, expected $EXPECTED_ACCOUNT — IAM is per account, so the role below is not the one GitHub calls"

# 1. The provider.
PROVIDER_ARN="$(aws iam list-open-id-connect-providers \
  --query "OpenIDConnectProviderList[?contains(Arn, '$HOST')].Arn | [0]" --output text 2>/dev/null || true)"
if [[ -z "$PROVIDER_ARN" || "$PROVIDER_ARN" == "None" ]]; then
  bad "no OIDC provider for $HOST in account $ACCOUNT"
  fix "aws iam create-open-id-connect-provider --url https://$HOST --client-id-list sts.amazonaws.com"
  exit 1
fi
ok "provider $PROVIDER_ARN"

PROVIDER_JSON="$(aws iam get-open-id-connect-provider \
  --open-id-connect-provider-arn "$PROVIDER_ARN" --output json)"
PROVIDER_URL="$(printf '%s' "$PROVIDER_JSON" | json 'json.load(sys.stdin)["Url"]')"
CLIENT_IDS="$(printf '%s' "$PROVIDER_JSON" | json '" ".join(json.load(sys.stdin).get("ClientIDList") or [])')"
printf '        Url=%s\n        ClientIDList=%s\n' "$PROVIDER_URL" "$CLIENT_IDS"

# IAM echoes the provider URL with or without the scheme depending on how it was
# created, so compare the host and only warn about the form.
URL_HOST="${PROVIDER_URL#https://}"
URL_HOST="${URL_HOST%/}"
if [[ "$URL_HOST" == "$HOST" ]]; then
  ok "provider URL host is $HOST"
  [[ "$PROVIDER_URL" == https://* ]] || printf '        note: Url is stored without the scheme; harmless here, the ARN is the same\n'
else
  bad "provider URL is '$PROVIDER_URL', expected $HOST"
fi
case " $CLIENT_IDS " in
  *" sts.amazonaws.com "*) ok "provider trusts the sts.amazonaws.com audience" ;;
  *) bad "provider ClientIDList lacks sts.amazonaws.com — this alone causes the error"
     fix "aws iam add-client-id-to-open-id-connect-provider --open-id-connect-provider-arn $PROVIDER_ARN --client-id-list sts.amazonaws.com" ;;
esac

# 2. The role and its trust policy.
if ! ROLE_ARN="$(aws iam get-role --role-name "$ROLE" --query Role.Arn --output text 2>/dev/null)"; then
  bad "no role named $ROLE in account $ACCOUNT"
  fix "bash scripts/create_github_oidc_role.sh   (then update the AWS_ROLE_ARN secret)"
  exit 1
fi
ok "role $ROLE_ARN"
printf '        the AWS_ROLE_ARN secret must be exactly that string\n'

TRUST="$(aws iam get-role --role-name "$ROLE" --query Role.AssumeRolePolicyDocument --output json)"
printf '        trust: %s\n' "$(printf '%s' "$TRUST" | python3 -c '
import json, sys
doc = json.load(sys.stdin)
for statement in doc.get("Statement", []):
    condition = statement.get("Condition", {})
    for operator, block in condition.items():
        for key, value in block.items():
            print(f"{operator} {key.split(\":\")[-1]} = {value}", end="; ")
print()
')"

printf '%s' "$TRUST" > /tmp/oidc_trust.json
AUD="$(json '
import json
doc = json.load(open("/tmp/oidc_trust.json"))
print(doc.get("Statement", [{}])[0].get("Condition", {}).get("StringEquals", {}).get("token.actions.githubusercontent.com:aud", ""))
')"
SUB="$(json '
import json
doc = json.load(open("/tmp/oidc_trust.json"))
print(doc.get("Statement", [{}])[0].get("Condition", {}).get("StringEquals", {}).get("token.actions.githubusercontent.com:sub", ""))
')"

[[ "$AUD" == "sts.amazonaws.com" ]] && ok "trust aud = sts.amazonaws.com" \
  || bad "trust aud is '${AUD:-<unset>}', must be sts.amazonaws.com"
if [[ "$SUB" == "$WANT_SUB" ]]; then
  ok "trust sub = $WANT_SUB"
else
  bad "trust sub is '${SUB:-<unset>}', must be $WANT_SUB"
  fix "REPO=$REPO BRANCH=$BRANCH bash scripts/create_github_oidc_role.sh, then re-read this role's trust"
fi

# 3. The permissions the workflow actually calls.
POLICIES="$(aws iam list-role-policies --role-name "$ROLE" --query 'PolicyNames' --output text)"
[[ -n "$POLICIES" ]] && ok "inline policies: $POLICIES" \
  || bad "role has no inline policy — a successful assume would fail on the first aws call"
fix "bash scripts/create_github_oidc_role.sh   (it is idempotent and re-attaches the policy)"

printf '\nverdict: %s\n' "$([[ $fail == 0 ]] && echo 'all checks passed — re-run the Deploy workflow' || echo 'fix the FAIL lines above, then re-run Deploy')"
exit "$fail"
