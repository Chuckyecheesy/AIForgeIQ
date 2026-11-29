# Supabase setup runbook (V1.1b)

How to stand up the Supabase project that D-066 (Postgres) and D-068 (Auth) selected, in the
order the work needs it. This is a **setup procedure**, not a decision: the decisions are in
`docs/decisions-log.md` and `specs/v1/v1.0-decision-brief.md`.

**What we use Supabase for:** Postgres, and Auth. **Not** the Data API (PostgREST), Storage or
Realtime — documents live in S3 and the app talks to Postgres directly through SQLAlchemy.

Facts below were checked against Supabase's documentation on 2026-11-29 (sources at the end).
Anything about a dashboard label is best-effort for the current UI; the connection strings and
the JWKS URL are the parts that matter and they are stable.

---

## 1. Create the project

1. supabase.com → **New project**. Organization: whatever the free org is.
2. **Project name:** `aiforgeiq` (the display name only; the project ref in the URL is generated).
3. **Database password:** use **Generate a password** and copy it into your password manager before clicking create — it is shown once, and it can only be reset later, which breaks every connection string already using it.
4. **Region:** pick the specific region nearest the Lambda region (for `us-east-1`, choose East US / North Virginia). Region cannot be changed after creation without a migration.
5. **GitHub (optional): skip it.** Our schema is Alembic's; connecting the repo here would invite a second migration mechanism (D-056).
6. **Data access toggles** — see §2 for why:
   - Enable Data API → **off**
   - Grant API access to new tables automatically → **off**
   - Enable RLS on new tables automatically → **on**
7. Plan: **Free** for now (D-069). Note the trade: Free pauses a project after **7 days of inactivity** and takes no automatic backups. Section 7 handles the pause.

## 2. Turn off what we do not use

**Disable the Data API.** It exposes the `public` schema over HTTP with the *publishable* key, which is public by design; with RLS not yet applied to our tables (D-070 defers RLS), every table in that schema would be readable and writable by anyone holding the key. We never call it, so switch it off in **Settings → API** (the Data API / PostgREST toggle). Storage and Realtime need nothing done — we do not use them, and they are inert without their own setup.

**Grant API access to new tables automatically: off.** It is the second half of the same exposure — it hands new `public` tables to the Data API's roles by default. Off is also what the dashboard recommends. With the Data API off, the form hides this toggle entirely; that is expected, not a setting we lost.

The form's warning that "client libraries like supabase-js need the Data API to query your database" is true for **database queries through the library** and does not apply to Auth: `supabase.auth.signInWithPassword` and friends talk to the Auth server, not PostgREST. Our frontend uses supabase-js for sign-in only, and the API uses SQLAlchemy for data.

**Enable RLS on new tables automatically: on.** It costs nothing for us (our own `postgres` role owns the tables and is not restricted by RLS) and it is a safety net: if the Data API is ever switched back on, or a table is created through the dashboard by mistake, the default answer is "no rows" rather than "all rows". Our Alembic-created tables still need the explicit RLS work deferred to D-070; this toggle only governs tables created through the dashboard.

Re-enable the Data API only if a later phase deliberately adopts PostgREST *with* RLS policies.

## 3. Copy the two connection strings

The Supabase dashboard's **Connect** dialog is the source of truth; do not compose the hostname
by hand — the `aws-N-<region>` prefix contains a pooler cluster index, not a region number. On the
project created 2026-11-29 it was `aws-2-us-east-1`, not `aws-0`; both pooler ports accepted TCP
connections from the development machine.

| Use | Mode | Port | Username | Why |
| --- | --- | --- | --- | --- |
| The application (Lambda, local API) | **Shared pooler, transaction** | `6543` | `postgres.<project-ref>` | Many short-lived connections; Supavisor multiplexes them |
| Alembic migrations (local and CI) | **Shared pooler, session** | `5432` | `postgres.<project-ref>` | Migrations need session state and prepared statements |

Do **not** use the direct connection (`db.<ref>.supabase.co:5432`) from GitHub Actions: it is
**IPv6-only** unless the paid IPv4 add-on is enabled, and GitHub's runners are IPv4-only. The
shared pooler is IPv4 on every plan, which is why both rows above use it. If your own network has
IPv6, the direct string works locally, but there is no reason to mix.

Transaction mode has two consequences that the code must honour (§6):

- **Prepared statements must be off.** With psycopg3, connect with `prepare_threshold=None`.
- **No session state across statements** — no `SET`, `LISTEN`, temp tables or advisory locks held
  across transactions. Per-transaction `SET LOCAL` is fine.

URL-encode the password if it contains `@ : / ? # % &`. A password with punctuation pasted raw
into a URL is the most common "invalid connection string" cause.

## 4. Configure Auth

**Authentication → Providers → Email:** enabled by default. For a judged demo, turn **Confirm
email** off so a new account can sign in immediately; turn it back on before any real pilot.

**Authentication → URL Configuration:**

- **Site URL:** the CloudFront distribution origin (e.g. `https://d111111abcdef8.cloudfront.net`).
- **Redirect URLs:** add every origin that will complete a sign-in — the CloudFront origin and
  `http://localhost:3000` for local work. Magic links and OAuth fail silently without the exact
  origin listed, and Supabase only honours the allow-list.

Email/password, magic link and TOTP are core. SAML SSO is plan-dependent and would be a separate
owner decision (D-068).

## 5. Keys, and how the API verifies a token

**Frontend** (safe to ship, it only reaches what RLS would allow — and we call no Supabase data
API from the browser):

- `NEXT_PUBLIC_SUPABASE_URL=https://<project-ref>.supabase.co`
- `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_...`

The legacy `anon` key and `service_role` key are deprecated by the end of 2026. Use the
publishable key. The `sb_secret_...` key bypasses RLS and is a server-only credential: this
project does not need it at all while the backend talks to Postgres directly, so do not put it in
`.env`, the frontend bundle or GitHub.

**Backend verification — no shared secret needed.** Projects created after 2025-10-01 sign access
tokens with an **asymmetric** key (ES256/RS256) and publish the public keys at:

```
https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json
```

So the API verifies locally with the public keys and caches them, rather than carrying the legacy
HS256 JWT secret in GitHub Actions as D-068 originally assumed. **Verified on the project created
2026-11-29:** the JWKS endpoint returned one `ES256`/`EC` key, so no JWT secret exists to manage.

```python
from jwt import PyJWKClient

jwks = PyJWKClient(f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json", cache_keys=True)
signing_key = jwks.get_signing_key_from_jwt(token)      # matched by `kid`
claims = jwt.decode(
    token,
    signing_key.key,
    algorithms=["ES256", "RS256"],
    audience="authenticated",
    issuer=f"{SUPABASE_URL}/auth/v1",
)
```

Two claim traps:

- `role` in a Supabase token is `"authenticated"` — Supabase's own role, **not** our
  `manufacturer-admin | reviewer | read-only`. Our role comes from the `memberships` row.
- `aud` is `"authenticated"`; always pass `audience` and `issuer` so a token minted for another
  project cannot be replayed here.

If the project is still on the **legacy symmetric** system (Settings → JWT Signing Keys shows
only the legacy secret), either migrate to asymmetric keys in the dashboard, or store the JWT
secret as a GitHub Actions secret and verify with `algorithms=["HS256"]`. Prefer the migration:
it removes a long-lived secret and gives zero-downtime rotation.

## 6. What the repository must change before it can use this

Supabase alone is not enough while the app defaults to SQLite. These are the V1.1b changes, listed so the setup has a visible finish line. **Status after D-077:** items 1–8 have landed. Item 7 (tenant-scoped `sha256`) is D-075, and
`TENANCY_MODE=enforced` is now required whenever `SUPABASE_URL` is set — the app refuses to start
with the demo principal behind a real provider (D-077). Item 8 is done for the dialect: D-073
migrated the real project and ran the V0 slice plus the V1.1b suite against it, though most older
suites still seed through SQLite helpers and stay on SQLite by construction.

1. **`DATABASE_URL` setting.** `backend/app/config.py` gains an optional URL; `backend/app/db.py`
   stops hardcoding `sqlite:///` and builds the engine from whichever is set, keeping
   `DATABASE_PATH` as the default so V0 stays local-first.
2. **Driver.** `psycopg[binary]` (psycopg3) in `backend/pyproject.toml`; SQLAlchemy URL
   `postgresql+psycopg://`.
3. **Lambda-safe pooling.** Small pool (`pool_size` 1–2, `max_overflow` 0) and
   `prepare_threshold=None` under the transaction pooler; no `NullPool` needed because Supavisor
   already pools.
4. **Alembic reads the URL.** `backend/migrations/env.py` currently always emits `sqlite:///...`;
   it must use `DATABASE_URL` when set, and skip `render_as_batch` for Postgres (batch mode is a
   SQLite workaround).
5. **`memberships`.** An Alembic revision adds the table D-068 specifies — the source of truth for
   tenant and role:

   ```sql
   create table memberships (
     id              bigserial primary key,
     user_subject    uuid not null references auth.users(id) on delete cascade,
     manufacturer_id integer not null references manufacturers(id) on delete cascade,
     role            text not null check (role in ('manufacturer-admin','reviewer','read-only')),
     email           text,
     created_at      timestamptz not null default now(),
     unique (user_subject)
   );
   ```

   One row per user: a user belongs to one manufacturer in V1. Multi-manufacturer membership is a
   schema change with a spec change, not an implementation detail.

   Creating the Auth user is a dashboard action; the row that gives it a tenant and role is one
   command, idempotent, so it is safe to re-run or to correct:

   ```bash
   uv run --project backend python scripts/grant_membership.py \
     --user '<auth user uuid>' --email '<their email>'
   ```

   `--manufacturer` defaults to `1` (the seeded tenant) and `--role` to `manufacturer-admin`; pass
   `--role reviewer` for a reviewer. Running it twice prints `unchanged`; changing the role prints
   `updated` and corrects the one row instead of adding a second.
6. **Principal resolver.** `app.state.principal_resolver` (the V1.1a seam) verifies the bearer
   token, loads the membership row and returns
   `Principal(tenant_id=..., role=..., name=email, source="session")`. No membership row → 401.
   `TENANCY_MODE=enforced` then becomes the deployed default; `demo` stays the local default.
7. **Tenant-scoped `sha256`.** `document_versions.sha256` is globally unique today; with several
   tenants the same file may legitimately exist in two corpora, so the constraint becomes
   tenant-scoped through `document → product → manufacturer`. This must land with the Postgres
   migration, not after it.
8. **Schema portability check.** The models were written for SQLite. Run the full suite against a
   Postgres database once before trusting the migration (a `supabase start` stack locally, or a
   throwaway project), because `AUTOINCREMENT`-style types, JSON columns and boolean defaults can
   differ between dialects.

## 7. Free-tier keep-alive (and its limit)

Free projects pause after **7 days with no activity**. A paused project fails the demo, so add a
daily GitHub Actions cron that runs one query through the session pooler:

```yaml
- cron: "17 3 * * *"
  # psql "$SUPABASE_MIGRATION_URL" -c 'select 1'
```

A pause is not data loss — the project can be restored from the dashboard — but it is downtime
and a bad judging experience. If judging could land after a quiet week, one month of **Pro ($25)**
also buys daily backups, which Free does not provide (V1.4 needs a dump strategy either way).

## 8. Verification commands

```bash
# 1. Session pooler (migrations path) — expect 1
psql "$SUPABASE_MIGRATION_URL" -c 'select 1'

# 2. Transaction pooler (app path) — expect 1
psql "$SUPABASE_APP_URL" -c 'select 1'

# 3. Schema from Alembic, once the URL-aware env.py lands
cd backend && uv run alembic upgrade head && uv run alembic check

# 4. The suite against Postgres, not SQLite
cd backend && uv run pytest -q

# 5. Demo data for the tenant (D-079): corpus, claims, conflicts,
#    calculations, a published passport, a change event and one research run
uv run --project backend python scripts/seed_demo_data.py
```

## 9. Where the values live

- **Local:** `.env` (gitignored) for the backend; `frontend/.env.local` for `NEXT_PUBLIC_API_BASE`, `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (D-078). `NEXT_PUBLIC_*` is inlined at build time, so a static export needs the same values in its build environment. `.env.example` (root and `frontend/`) carries the **names only**.
- **CI/production:** GitHub Actions secrets (D-067) — `DATABASE_URL` (transaction pooler),
  `MIGRATION_DATABASE_URL` (session pooler), `SUPABASE_URL`; frontend build variables
  `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` are public by design and
  can be plain workflow variables.
- **Never:** the database password, the `sb_secret_...` key, or a legacy JWT secret in the
  repository, the frontend bundle, a log line or this chat.

## Sources (checked 2026-11-29)

- Connection modes, IPv4/IPv6 and the migration guidance:
  https://supabase.com/docs/guides/database/connecting-to-postgres
- Supavisor transaction vs session mode: https://supabase.com/docs/guides/troubleshooting/supavisor-and-connection-terminology-explained-9pr_ZO
- IPv4/IPv6 compatibility and the IPv4 add-on:
  https://supabase.com/docs/guides/troubleshooting/supabase--your-network-ipv4-and-ipv6-compatibility-cHe3BP
- JWT signing keys (asymmetric default for projects created after 2025-10-01):
  https://supabase.com/docs/guides/auth/signing-keys
- JWKS endpoint: https://supabase.com/docs/guides/auth/jwts
- Publishable/secret keys and the anon/service_role deprecation:
  https://supabase.com/docs/guides/api/api-keys

---

## 10. Rotating the database password

Rotate immediately if the password was ever shown to someone, pasted somewhere it should not be, or
after any doubt. Rotation is a password change, not a data change: nothing is lost, and open
connections are dropped and must reconnect.

1. **Dashboard → Project Settings → Database → Reset database password.** Generate one; copy it
   before closing the dialog. Letters and digits avoid URL-encoding questions, but symbols are fine
   — `scripts/set_db_password.sh` percent-encodes them.
2. **Update `.env` from the terminal, never through chat or shell history:**

   ```bash
   bash scripts/set_db_password.sh    # hidden prompt, writes both pooler URLs
   ```

3. **Verify** (both must answer `1`; the app URL is the transaction pooler, the migration URL the
   session pooler):

   ```bash
   cd backend && uv run python - <<'PY'
   from sqlalchemy import create_engine, text
   from backend.app.config import Settings
   for url in (Settings().database_url, Settings().migration_database_url):
       with create_engine(url).connect() as connection:
           print(connection.execute(text("select 1")).scalar())
   PY
   ```

4. **Re-run the gate commands** so the new credential is proven, not assumed:

   ```bash
   uv run alembic -c backend/alembic.ini check          # no drift
   TEST_POSTGRES_URL="$(uv run python -c 'from backend.app.config import Settings;print(Settings().migration_database_url)')" \
     uv run pytest -q ../tests/test_postgres_smoke.py ../tests/test_v11b_membership_auth.py
   ```

5. **Anything else holding the old value must be updated too:** the GitHub Actions secret
   (`DATABASE_URL`, D-067) and, once it exists, the Lambda environment. Nothing else should hold
   it — the `supabase` CLI, the frontend and the publishable key never do.

**The Postgres test suites empty the database they are pointed at.** `tests/conftest.py`
truncates every table in `public` between tests, so `TEST_POSTGRES_URL` must name a scratch
database — never this project's. The harness now refuses an unmarked one: the database name must
contain `test` (`postgres_test`, `aiforgeiq_test`), or the run must set
`TEST_POSTGRES_ALLOW_TRUNCATE=1` deliberately. Pointed at the project database it stops before the
first test with `TEST_POSTGRES_URL refused: database 'postgres' is not marked as a test database`
and exit status 2.

**If the password was exposed:** rotation is sufficient. The credential grants database access only;
it does not grant the Supabase account, the project's API keys, or AWS. Confirm `.env` was never
committed (`git log --all -- .env` returns nothing), and do not reuse the exposed value anywhere.

### If the prompt echoes, stop

`read -s` only hides input when stdin is a real terminal. In an embedded or piped panel it can
echo the password to the screen — which puts it in that panel's scrollback and in any transcript
that captured it. If that happens, treat the value as exposed and rotate again. Two safe paths:

- **Edit `.env` yourself** in an editor: replace the password in both pooler lines.
- **Use a file** so nothing is typed at a prompt:

  ```bash
  # save the value with an editor, then
  bash scripts/set_db_password.sh --file /path/to/password-file
  rm /path/to/password-file
  ```

The script now refuses to prompt when stdin is not a TTY, rather than risk echoing.
