#!/usr/bin/env bash
# Set (or rotate) the Postgres password in .env without printing it.
#
# The password is read from stdin with echo off, percent-encoded (a password with
# @ : / ? # % must be encoded inside a URL), and substituted into DATABASE_URL and
# MIGRATION_DATABASE_URL. Nothing is echoed, written to shell history, or logged.
#
#   bash scripts/set_db_password.sh
#
# .env is gitignored; no credential reaches the repository.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ ! -f .env ]; then
  echo "no .env at $ROOT/.env" >&2
  exit 1
fi

if ! grep -q '^DATABASE_URL=' .env; then
  echo "no DATABASE_URL in .env; add the Supabase lines first (docs/supabase-setup.md)" >&2
  exit 1
fi

read -rsp "Database password (input hidden): " PASSWORD
echo
if [ -z "${PASSWORD}" ]; then
  echo "empty password; nothing changed" >&2
  exit 1
fi

ENCODED="$(PASSWORD="$PASSWORD" python3 - <<'PY'
import os
import urllib.parse

print(urllib.parse.quote(os.environ["PASSWORD"], safe=""))
PY
)"

ENCODED="$ENCODED" python3 - <<'PY'
import os
import re
from pathlib import Path

encoded = os.environ["ENCODED"]
path = Path(".env")
text = path.read_text()

pattern = re.compile(
    r"(postgres\.[a-z0-9]+:)"          # pooler user: postgres.<ref>
    r"[^@]*"                            # the current (or placeholder) password
    r"(@aws-[0-9]+-[a-z0-9-]+\.pooler\.supabase\.com:\d+/postgres)"
)
new, count = pattern.subn(r"\g<1>" + encoded + r"\g<2>", text)
if count == 0:
    raise SystemExit("no pooler URL matched in .env; nothing changed")

path.write_text(new)
print(f"updated {count} connection string(s) in .env")
PY
