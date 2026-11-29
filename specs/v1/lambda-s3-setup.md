# Spec — V1.0 deployment: S3 + CloudFront frontend, API Gateway + Lambda API

**Status:** the console values and the code boundary, 2026-11-29. Part of this exists in the repo (`backend/app/storage.py`, `handler.py`, the `S3_BUCKET` settings); the rest is the deployment this document defines. Every value below is what to type or paste, not a preference.

**Shape (D-084, superseding the API-entry half of D-070):**

```
browser ─┬─ /*      → CloudFront (OAC) → private S3 ______  static export of frontend/out
         ├─ /api/*  → CloudFront → API Gateway HTTP API → Lambda aiforgeiq-api (Mangum → FastAPI)
         └─ (upload) → presigned PUT → S3 documents bucket ─→ ObjectCreated → Lambda aiforgeiq-ingest
                                                                              → processing_jobs → evidence
```

Postgres and auth are Supabase (D-068/D-072), secrets arrive from GitHub Actions at deploy (D-070/D-005).

**Why not Next.js on Lambda:** every page under `frontend/app` is a `"use client"` component, with no route handlers, middleware, `next/image` or ISR. A Node Lambda would serve static files with no CDN cache, no custom domain (Function URLs have neither) and one invocation per `/_next/static` chunk. Static export removes the Node runtime entirely; Python 3.13 is the only runtime in the system.

**Why API Gateway now, when D4 recorded Function URLs:** the dashboard needs one origin (session, CORS, a stable callback URL) and a domain without hand-rolling routing. HTTP API gives that natively at ≈$1.00 per million requests — ≈$0.10/month at the planning workload. The owner approved it on 2026-11-29 (D-084). CloudFront was already approved (D-070).

---

## 1. Resources

| # | Resource | Name | Purpose |
| --- | --- | --- | --- |
| 1 | S3 bucket | `aiforgeiq-web-<account-id>-us-east-2` | static `out/` of the dashboard, **private**, CloudFront-only |
| 2 | S3 bucket | `aiforgeiq-docs-<account-id>-us-east-2` | uploaded documents + research pages + generated artifacts |
| 3 | CloudFront distribution | one distribution, two origins | S3 origin (OAC) default; API Gateway origin on `/api/*` |
| 4 | API Gateway HTTP API | `aiforgeiq-api` | `ANY /{proxy+}` → `aiforgeiq-api` Lambda |
| 5 | Lambda | `aiforgeiq-api` | FastAPI via Mangum (`handler.api_handler`) |
| 6 | Lambda | `aiforgeiq-ingest` | S3 event → enqueue + drain (`handler.ingest_handler`) |
| 7 | CloudFront Function | `passport-rewrite` | `/passport/<id>` → `/passport/index.html?public_id=<id>` |

**Two buckets, not one.** The web bucket is world-readable through CloudFront and holds build output; the documents bucket is private and holds tenant data. Mixing them would put a CDN behaviour in front of client documents. If one bucket is preferred, keep the documents prefix out of every cache behaviour and give the web assets their own prefix — but two buckets is the version that cannot go wrong.

**Region:** one region for both functions and both buckets, `us-east-2`. An S3 notification cannot cross regions, and neither can an OAC-signed origin.

**Deployed name (2026-11-29, D-089):** the pilot's documents bucket is `aiforgeiq-docs-029678959482-us-east-2-b`. S3 bucket names are global, and the canonical name above was held for several minutes by a bucket created in another AWS account, so the deployment took a `-b` suffix; the IAM policy in §7 and `S3_BUCKET` on both functions name the suffixed bucket literally. A fresh environment can use the canonical name.

---

## 2. S3 bucket — documents

Create bucket → **Block all public access: ON (all four)** → ACLs disabled (`BucketOwnerEnforced`) → **Bucket Versioning: Enable**.

| Setting | Value |
| --- | --- |
| Default encryption | SSE-S3 (`AES256`); the storage adapter also sets it per object |
| Object Ownership | Bucket owner enforced (ACLs disabled) |
| Public access | blocked, all four |
| Versioning | enabled — versions are immutable by design |
| Static website hosting | **off** |

**Bucket policy** — TLS only, no anonymous principal:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "DenyInsecureTransport",
    "Effect": "Deny",
    "Principal": "*",
    "Action": "s3:*",
    "Resource": ["arn:aws:s3:::aiforgeiq-docs-<account-id>-us-east-2",
                 "arn:aws:s3:::aiforgeiq-docs-<account-id>-us-east-2/*"],
    "Condition": {"Bool": {"aws:SecureTransport": "false"}}
  }]
}
```

**CORS** (the browser `PUT`s a presigned upload straight here):

```json
[{"AllowedOrigins": ["https://<distribution-domain>"],
  "AllowedMethods": ["PUT"],
  "AllowedHeaders": ["*"],
  "ExposeHeaders": ["ETag"],
  "MaxAgeSeconds": 3000}]
```

**Lifecycle:** abort incomplete multipart uploads after 1 day; delete noncurrent versions after the retention period chosen in V1.4 (nothing is deleted by default in V1.0 — the app never deletes published evidence).

**Event notification:** `s3:ObjectCreated:*`, suffix `.pdf` and `.xlsx` (two notifications), destination `aiforgeiq-ingest`. S3 filters support one prefix and one suffix, so per-tenant prefix filtering is not possible; the handler resolves the key to its row instead.

**Object keys** are written by the application, not the client: `{manufacturer_id}/{version_id}_{filename}` and `research/{manufacturer_id}/…` (D-076). A guessed key stays inside its own prefix, and `storage._checked_key` refuses `..`, a leading `/`, a backslash or a drive letter before any backend sees it.

---

## 3. S3 bucket — web assets

| Setting | Value |
| --- | --- |
| Block public access | **ON** — CloudFront reaches it through OAC, never publicly |
| Versioning | enabled (cheap rollback of a bad deploy) |
| Encryption | SSE-S3 |

**Bucket policy** — CloudFront OAC only:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "AllowCloudFrontOAC",
    "Effect": "Allow",
    "Principal": {"Service": "cloudfront.amazonaws.com"},
    "Action": "s3:GetObject",
    "Resource": "arn:aws:s3:::aiforgeiq-web-<account-id>-us-east-2/*",
    "Condition": {"StringEquals": {"AWS:SourceArn": "arn:aws:cloudfront::<account-id>:distribution/<DIST_ID>"}}
  }]
}
```

Deploy is `aws s3 sync frontend/out/ s3://aiforgeiq-web-…/ --delete` followed by an invalidation of `/*` — from GitHub Actions with OIDC, never from a laptop.

---

## 4. CloudFront distribution

| Console field | Value |
| --- | --- |
| Origin 1 (default) | S3 REST endpoint of the web bucket, **Origin access control (OAC)**, sign requests |
| Origin 2 | `https://<api-id>.execute-api.us-east-2.amazonaws.com`, **HTTPS only** |
| Default behavior `*` | Origin 1; cache policy **CachingOptimized**; no cookies/headers forwarded |
| Behavior `/api/*` | Origin 2; cache policy **CachingDisabled**; origin request policy **AllViewerExceptHostHeader** (forwards `Authorization`, query, cookies, body — and leaves `Host` to CloudFront); allowed methods GET/HEAD/OPTIONS/PUT/POST/PATCH/DELETE |
| Compress objects | on |
| Viewer protocol policy | Redirect HTTP → HTTPS |
| Custom error responses | 403 and 404 → `/index.html`, response code **200**, TTL 0 |
| Alternate domain name | optional; needs an ACM certificate in **us-east-1** |
| Function | `passport-rewrite` on default behavior, **viewer request** |

**`AllViewerExceptHostHeader` on `/api/*` is not optional, and `AllViewer` is the wrong choice.** `AllViewer` forwards the viewer's `Host` header too, and API Gateway answers `403 {"message":"Forbidden"}` for a Host it does not own — observed on 2026-11-29, recorded in D-092. It reads like an auth failure and is a header failure. With no origin request policy at all, CloudFront strips `Authorization` and every operator call is a `401` instead.

**`passport-rewrite`** (CloudFront Functions, runtime `cloudfront-js-2.0`):

```js
function handler(event) {
  var request = event.request;
  var uri = request.uri;
  var passport = uri.match(/^\/passport\/([^\/]+)\/?$/);
  if (passport) {
    request.uri = "/passport/index.html";
    request.querystring.public_id = { value: passport[1] };
  } else if (!uri.includes(".")) {
    request.uri = uri.endsWith("/") ? uri + "index.html" : uri + "/index.html";
  }
  return request;
}
```

This is what keeps printed passports, QR codes and `qr_target` working: they all address `/passport/<public_id>`, which stays the public URL. Only the internal route moves to the query form (D-070 item 4).

The repository carries both halves of the frontend deploy:

- `scripts/cloudfront_passport_rewrite.js` — this function, as source. `aws cloudfront create-function … --function-code fileb://scripts/cloudfront_passport_rewrite.js`, then `publish-function`.
- `scripts/deploy_frontend.sh` — `FRONTEND_BUCKET=… DISTRIBUTION_ID=… scripts/deploy_frontend.sh` syncs `frontend/out` and issues a `/*` invalidation. It refuses an account other than `EXPECTED_AWS_ACCOUNT` (D-089) and honours `DRY_RUN=1`. HTML and route `.txt` payloads are uploaded with `max-age=0,must-revalidate` while `_next/static` is immutable, so a redeploy is visible without waiting out a TTL (D-091).

**The export is built by `scripts/build_frontend.sh`, not by a bare `npm run build`.** Next gives `.env.local` precedence over `.env.production`, so a workstation build baked `NEXT_PUBLIC_API_BASE=http://localhost:8000` into the bundle; served from `https://<distribution>/` that is a mixed-content request to the viewer's own machine, and every panel renders **`Failed to fetch`** with a `200` health endpoint behind it (D-093). The script builds with a same-origin base (`"/"`, stripped to `""` by `lib/api.ts` so fetches hit `/api/...` on the page's own origin) and fails if `localhost:8000` survives into `out/`.

---

## 5. Lambda — `aiforgeiq-api`

Create function → **Author from scratch**.

| Console field | Value |
| --- | --- |
| Function name | `aiforgeiq-api` |
| Runtime | **Python 3.13** |
| Architecture | x86_64 |
| Permissions | create a new role, then attach the scoped policy in §7 |
| Advanced: VPC | **none** (Supabase is reachable over the public internet) |
| Advanced: Durable execution | **off** |
| Advanced: EC2 capacity provider | **off** |
| Memory | 1024 MB |
| Timeout | **29 s** |
| Reserved concurrency | **5–10** — this caps database connections and is the only throttle |
| Ephemeral storage | 512 MB default (nothing durable lives there) |
| Handler | `handler.api_handler` |
| Code | the zip from §8 |

**Environment variables** (4 KB aggregate; no secrets in the repository):

| Name | Value |
| --- | --- |
| `DATABASE_URL` | Supabase **transaction pooler**, port 6543 |
| `SUPABASE_URL` | `https://<project>.supabase.co` |
| `SUPABASE_JWT_AUDIENCE` | `authenticated` |
| `TENANCY_MODE` | `enforced` — the app refuses to start with `SUPABASE_URL` set and demo mode (D-077) |
| `PUBLIC_BASE_URL` | `https://<distribution-domain>` — this string is baked into the published QR code |
| `S3_BUCKET` | `aiforgeiq-docs-<account-id>-us-east-2` |
| `S3_REGION` | `us-east-2` |
| `VECTOR_INDEX` | `off` — the package carries no Chroma, so search is BM25-only (D-088) |
| `LLM_PROFILE` | `openrouter`, or `off` for the degraded path |
| `OPENROUTER_API_KEY` | the provider key, entered in the function's environment — **never** a GitHub secret (see the note below) |
| `OPENROUTER_MODEL` | `qwen/qwen3.8-27b` — the measured default (D-021); omit to accept it |
| `OPENROUTER_REASONING_ENABLED` | `false` — reasoning was both costlier and less complete on the AMB-230 sample (D-021 addendum) |
| `OPENROUTER_TIMEOUT_SECONDS` | `20` — **below** this function's 29 s ceiling, so a slow upstream degrades to the deterministic excerpt instead of being cut off by API Gateway |
| `UPLOAD_DIR` | `/tmp/uploads` — scratch only; `S3_BUCKET` is what stores documents |

**Do not set `DATABASE_PATH`.** `Settings._explicit_path_wins` nulls `database_url` whenever it is exported: one stray variable and the function silently serves a local SQLite file.

**Do not set `JOBS_CONSUMER`.** `handler.py` builds its Settings with `jobs_consumer=False`; a Lambda must not own a polling thread.

**The generative provider is configured in the environment, not at deploy time.** §14's workflow replaces code only — it does not touch environment variables — so `OPENROUTER_API_KEY` is pasted into the console on **both** functions and is never stored in GitHub. Both matter: `aiforgeiq-api` answers `POST /api/ask`, and `aiforgeiq-ingest` performs extraction, so a key on the API function alone leaves every upload extracting with the deterministic rule extractor while only Ask uses the model. `LLM_PROFILE=openrouter` on both functions is the switch; with the key absent the factory logs a warning and returns `OffLLM` (manual claim entry only) rather than failing, and `GET /api/dashboard`'s `provider_status.llm` reports what is actually answering — which is how a live provider is confirmed without reading logs.

The provider's own timeout is set per function because their ceilings differ: **20 s** here (inside the 29 s API Gateway limit, so `OpenRouterLLM`'s failure path returns the deterministic excerpt of the best-supported unit) and **120 s** on `aiforgeiq-ingest`, which has 900 s and needs to survive a full document's extraction.

**No Function URL.** The API is reachable only through API Gateway, which is what the dashboard calls.

---

## 6. Lambda — `aiforgeiq-ingest`

| Console field | Value |
| --- | --- |
| Function name | `aiforgeiq-ingest` |
| Runtime | Python 3.13, x86_64 |
| Handler | `handler.ingest_handler` |
| Memory | 2048 MB (PyMuPDF on page-rendering PDFs) |
| Timeout | 900 s |
| Ephemeral storage | 1024 MB |
| Reserved concurrency | 2–5 (each invocation drains the queue; too many is wasted) |
| Trigger | S3 `aiforgeiq-docs-…`, `ObjectCreated:*`, suffixes `.pdf`, `.xlsx` |
| Environment | identical to §5 |

`scripts/create_ingest_function.sh` provisions everything above — execution role with an inline `s3:GetObject`/`s3:DeleteObject` policy, the function on the API's environment map, the two-suffix bucket notification (S3 allows one suffix per filter, so `.pdf` and `.xlsx` need one configuration each), and `INGEST_FUNCTION_NAME` on `aiforgeiq-api`. It is idempotent, refuses the wrong account, and merges the API's environment rather than replacing it — a `--environment` call with a fresh map would silently drop `DATABASE_URL`. Run it from CloudShell after both packages are in `deploy/`; the console fields above are what it performs and what to inspect when a step fails.

The handler treats the notification as a hint: it resolves the key to its `document_versions` row, calls `enqueue_ingest` (idempotency key `ingest:version:<id>`, so a redelivered event cannot start a second run), then drains. A key with no row is logged and dropped — S3 can deliver before the upload transaction commits, and the redelivery finds the row once it has.

---

## 7. IAM

`aiforgeiq-api` role:

```json
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["s3:GetObject","s3:PutObject"],
  "Resource":"arn:aws:s3:::aiforgeiq-docs-<account-id>-us-east-2/*"},
 {"Effect":"Allow","Action":["lambda:InvokeFunction"],
  "Resource":"arn:aws:lambda:us-east-2:<account-id>:function:aiforgeiq-ingest"},
 {"Effect":"Allow","Action":["logs:CreateLogStream","logs:PutLogEvents"],"Resource":"*"}
]}
```

`aiforgeiq-ingest` role: `s3:GetObject` + `s3:DeleteObject` on the documents bucket, the same log permissions, and nothing else. Neither role gets `s3:*`, `s3:ListBucket`, or any `lambda:*` beyond the one named function.

---

## 8. Packaging

**Two packages, neither containing Chroma** (D-088). The full dependency set measures **610 MB** unzipped against Lambda's 250 MB limit, so each function gets a pinned set instead of the lock-wide graph: the API omits `pymupdf` and `chromadb`; ingest omits `chromadb`, omits `webrouter`/`qrcode` and adds `pymupdf` installed with `--no-deps` (its 2.x metadata pulls `onnxruntime` for a layout feature this parser never loads — verified with the module blocked and a real PDF/XLSX parsed).

```bash
cd backend
# 1. Pinned sets, versions taken from the frozen lock (uv export --frozen
#    --no-dev --no-emit-project | grep -E '^(name)==').
#    Common: fastapi sqlalchemy pydantic pydantic-settings httpx python-multipart
#            rank-bm25 psycopg[binary] pyjwt[crypto] mangum boto3 openpyxl alembic
#    API:    common + qrcode[pil] + webrouter
#    Ingest: common only
uv pip install --python-platform x86_64-manylinux_2_28 --python-version 3.13 \
  --target /tmp/pkg_api --no-cache -r /tmp/req_api.txt
uv pip install --python-platform x86_64-manylinux_2_28 --python-version 3.13 \
  --target /tmp/pkg_ingest --no-cache -r /tmp/req_ingest.txt
uv pip install --python-platform x86_64-manylinux_2_28 --python-version 3.13 \
  --target /tmp/pkg_ingest --no-cache --no-deps "pymupdf==2.2"

# 2. Code by name. NEVER `cp -r backend`: backend/.venv is 631 MB and would be
#    zipped with it, and migrations/, seed.py and the caches are not runtime.
cd ..
for d in /tmp/pkg_api /tmp/pkg_ingest; do
  tar -cf - --exclude='__pycache__' handler.py backend/__init__.py backend/app \
    | tar -xf - -C "$d"
done

# 3. Strip package metadata (43 MB) and the ONNX layout engine (50 MB) —
#    except psycopg's. psycopg/version.py reads importlib.metadata and falls
#    back to "0.0.0.0" when its distribution is missing, and SQLAlchemy's
#    postgresql+psycopg dialect refuses a DBAPI below 3.0.2. Dropping it
#    fails the first invocation with a database configured (D-090).
find /tmp/pkg_api /tmp/pkg_ingest -name '*.dist-info' ! -name 'psycopg*' \
  -prune -exec rm -rf {} +
rm -rf /tmp/pkg_ingest/pymupdf/layout

# 3a. Assert the metadata that has to survive actually survived. Without this
#     the failure is invisible until DATABASE_URL is set on a deployed function.
for d in /tmp/pkg_api /tmp/pkg_ingest; do
  PYTHONPATH="$d" python3 -S -c \
    "from importlib import metadata; print(metadata.version('psycopg'))"
done   # must print the pinned version, never 0.0.0.0

# 4. Zip.
(cd /tmp/pkg_api && zip -qr ../aiforgeiq-api.zip .)
(cd /tmp/pkg_ingest && zip -qr ../aiforgeiq-ingest.zip .)
```

**Measured 2026-11-29** (D-088; re-measured in D-090 once psycopg's metadata was restored):

| Package | Unzipped | Zipped | Files |
| --- | --- | --- | --- |
| `aiforgeiq-api.zip` | **179.1 MB** (183,360 KB) | 60.7 MiB | 5,848 |
| `aiforgeiq-ingest.zip` | **201.2 MB** (206,020 KB) | 74.9 MiB | 4,668 |

Both clear the **250 MB unzipped** ceiling. Both exceed the **50 MB** `--zip-file` upload limit, so neither is uploaded directly — copy each to the documents bucket and deploy from there:

```bash
aws s3 cp aiforgeiq-api.zip s3://aiforgeiq-docs-<account-id>-us-east-2/deploy/aiforgeiq-api.zip
aws lambda update-function-code --function-name aiforgeiq-api --region us-east-2 \
  --s3-bucket aiforgeiq-docs-<account-id>-us-east-2 --s3-key deploy/aiforgeiq-api.zip
```

`--python-platform` is what makes the wheel set correct: a macOS build produces `pymupdf`/`psycopg` wheels the Lambda cannot load. The `deploy/` prefix is not a tenant prefix and the bucket is private, so no client-facing path reaches it, and the lifecycle rule on noncurrent versions applies to it as it does to documents.

If a future dependency pushes either package past 250 MB, the fallback is a container image (10 GB limit), which needs **ECR** — a policy-10 service that has not been approved.

---

## 9. API Gateway HTTP API

| Console field | Value |
| --- | --- |
| Type | **HTTP API** (not REST — 3.5× the price for request validation we do not use) |
| Name | `aiforgeiq-api` |
| Integration | Lambda, `aiforgeiq-api`, payload format 2.0 |
| Route | `ANY /{proxy+}` |
| Stage | `$default`, **auto-deploy on** |
| CORS | left off — the browser is same-origin through CloudFront; the app's own `CORSMiddleware` covers `localhost:3000` in development |
| Throttling | default stage limits are fine; reserved concurrency on the Lambda is the real ceiling |

**Limits that shape the design:** 30 s integration timeout (the Lambda's 29 s fits), 10 MB request payload. **Uploads therefore never traverse API Gateway** — a 25 MB document goes `presign → S3 → event`, which is also why the SPA needs the CORS rule in §2.

---

## 10. The upload flow this implies

1. `POST /api/documents/presign` — resolves the principal, checks the product is theirs, allocates the `document_versions` row, returns a presigned `PUT` and the tenant-prefixed key. Implemented (D-087); it answers `503` when `S3_BUCKET` is unset, which is how local development keeps using multipart.
2. Browser `PUT`s the bytes to S3 with `Content-Type` only. The ETag is not the sha256.
3. `ObjectCreated` → `aiforgeiq-ingest` → downloads the object, **recomputes sha256 server-side** (a client-declared hash is never evidence), compares it with the row, claims the job.
4. Parsing, extraction, indexing and the review queue are unchanged from V0.

---

## 11. What the repository provides, and what is still missing

Provided on 2026-11-29 (D-085):

- `backend/app/storage.py` — `Storage` protocol, `LocalStorage` (`UPLOAD_DIR`), `S3Storage` (private bucket, SSE-S3 per object), `build_storage(settings)`; key validation on both backends.
- `handler.py` — `api_handler` (Mangum, boot-once lifespan) and `ingest_handler` (S3 event → enqueue → drain).
- `S3_BUCKET` / `S3_REGION` settings; `.env.example` names only; `mangum` and `boto3` in `pyproject.toml`.
- Uploads, research pages and ingestion all read and write bytes through `app.state.storage`; no business logic builds a path.
- **D-088** — `VECTOR_INDEX=off` and `NullVectorIndex`, with `chromadb` imported lazily so a package need not contain it; §8's two packages measure **179.1 MB** (API) and **201.2 MB** (ingest) unzipped after D-090 restored psycopg's metadata.

Missing before this deployment can serve the V0 slice:

1. ~~`POST /api/documents/presign` and the dashboard's upload call~~ — **done (D-087).** The dashboard computes sha256 in the browser, asks for the PUT, sends the bytes straight to the bucket, and falls back to multipart on the `503` that a bucket-less deployment returns.
2. ~~**The static-export conversion** (D-070)~~ — **done 2026-11-29.** `output: "export"` plus `trailingSlash: true` in `next.config.ts`; `app/passport/[public_id]/page.tsx` is now `app/passport/page.tsx`, reading `useSearchParams` inside a Suspense boundary; the three internal links (dashboard, evidence, navigation) and `e2e/passport.spec.ts` use the query form. Evidence: `npm run build` exports `out/` with `passport/index.html`, `npm run lint` clean, `npx playwright test e2e/passport.spec.ts` → **3 passed**. `trailingSlash` is what makes the §7 function's `/passport/index.html` target exist at all — the backend keeps emitting `/passport/<id>` for QR codes (D-070 item 4), so nothing server-side changed.
3. ~~`POST /api/products/{id}/process` dispatch~~ — **done (D-087).** `backend/app/dispatch.py` invokes `INGEST_FUNCTION_NAME` asynchronously from the API role (already scoped in §7) and reports `dispatch: in_app | invoked | failed`; a dispatch failure leaves the durable rows queued rather than failing the request.
4. **The migration runner.** Alembic runs in CI against the session pooler (D-071), never in a Lambda: `_require_schema` fails fast on a cold start that has not been migrated, by design.
5. **Tenant scoping of reads is unchanged** — `storage.read(key)` trusts the key, and the key comes from an already-scoped row. If a future route ever accepts a client-supplied key, it must resolve it through the row, never straight into storage.

### Deployed 2026-11-29 (`029678959482`, `us-east-2`)

`aiforgeiq-api` is live and serving. This is the observation, not a plan:

| Fact | Value |
| --- | --- |
| Code | `deploy/aiforgeiq-api.zip`, 63,613,855 B, handler `handler.api_handler`, 1024 MB, 29 s |
| Environment (names only) | `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_JWT_AUDIENCE`, `TENANCY_MODE=enforced`, `PUBLIC_BASE_URL` (still `http://localhost:3000`, see §5), `S3_BUCKET`, `S3_REGION`, `UPLOAD_DIR=/tmp/uploads`, `LLM_PROFILE=off`, `VECTOR_INDEX=off` |
| Environment encryption | Lambda-managed `aws/lambda`; no customer key, no KMS grant (D-084) |
| Bucket | `aiforgeiq-docs-029678959482-us-east-2-b`, four public-access blocks, versioned, SSE-S3 (D-089) |
| First cold start that served | `INIT_REPORT Init Duration: 4040.27 ms`, `Max Memory Used: 155 MB`, `GET /api/health` → **200** |
| HTTP API | `aiforgeiq-api`, id `8gq1w623ba`, endpoint `https://8gq1w623ba.execute-api.us-east-2.amazonaws.com`, route `ANY /{proxy+}` → Lambda 2.0, stage `$default` with auto-deploy |
| Reachable over HTTPS | `curl $URL/api/health` → `200 {"status":"ok"}`; `curl -o /dev/null -w '%{http_code}' $URL/api/dashboard` → **401** (no bearer) |
| Edge | CloudFront `E3ABP4O0N5AJYH` → `d3shv1r8etvbar.cloudfront.net`; S3 origin with OAC, `/api/*` → the HTTP API on `AllViewerExceptHostHeader`, `passport-rewrite` on the default behavior's viewer request, `index.html` root object, 403/404 → `/index.html` 200 |
| Serving through the edge | `curl https://d3shv1r8etvbar.cloudfront.net/` → `200`; `…/api/health` → `200 {"status":"ok"}`; `…/evidence/` → `200` (SPA fallback); `…/passport/not-a-real-id` → `200` (rewrite serves the shell) |

| Ingest function | `aiforgeiq-ingest`, 78,559,153 B, `handler.ingest_handler`, 2048 MB, 900 s, 1024 MB ephemeral; role `aiforgeiq-ingest-role` with `s3:GetObject`/`s3:DeleteObject` only (D-091 script) |
| Ingest trigger | `ObjectCreated:*` on `.pdf` and `.xlsx` — two configurations, one suffix each, invoke permission scoped to the bucket |
| Ingest boot | S3 event for an unknown key → `{'queued': [], 'processed': 0}`, `s3 notification for an unknown object key` logged and dropped, `Init Duration: 3977.78 ms`, `Max Memory Used: 155 MB` |

That retires most of the packaging unknown in D-088: both manylinux wheel sets import under AL2023, `chromadb` is genuinely absent from the artifact, psycopg's version gate passes on the retained metadata (D-090), and the ingest function reaches Postgres and the migrated schema. **One claim stays open:** `pymupdf` is imported lazily inside `backend/app/parsing/__init__.py`, so a boot that drops an unknown key never loads it. The manylinux wheel is proven present in the artifact and proven to import on macOS — not yet proven to import under AL2023. The first real parse answers it; until then this spec does not claim it. Boot costs **4.0 s of the 10 s init budget** and **155 MB of 1024 MB**, so the BM25-only index carries no cold-start problem at demo scale — the number the spec had been carrying as unmeasured.

Two of those findings are cheaper to learn here than in production: a `FileNotFoundError`/`Read-only file system` on `data/` means `DATABASE_URL` is unset and the SQLite default is being reached for (Lambda's `/var/task` is read-only, only `/tmp` writes); and a `KeyError: 'sourceIp'` from `mangum/adapter.py` means the test event is not a real API Gateway v2 event — the handler is correct, the payload was trimmed too far.

**Still missing before the V1.0 gate:** the CloudFront distribution and its `passport-rewrite` function (§7) serving the now-built export (item 2 is done), the `aiforgeiq-ingest` function (§6), and the §12 evidence lines that depend on those two. The API Gateway endpoint exists (§9), so the "API in front" item above is complete.

---

## 12. Verification (AT-018)

Each line is a command or a console observation, not an assertion that it was run:

1. `aws s3api get-public-access-block --bucket …` → all four `true`.
2. Anonymous `GET` of a document URL → `403`; anonymous `GET` of a web asset → `403` (OAC only).
3. `aws s3api get-bucket-encryption` → `AES256` default.
4. Upload with a presigned URL, then confirm the object key starts with the uploading tenant's `manufacturer_id/`.
5. A presigned URL issued for one tenant's key returns `403` after expiry, and a key from another tenant is never issued (the row is scoped).
6. A file larger than the declared limit is rejected before a presigned URL is issued.
7. `curl -X PUT http://<bucket>.s3…` (plain HTTP) → `403` from the TLS-deny policy.
8. `curl https://<distribution>/api/health` → `200`; the same without `Authorization` on an operator route → `401`.
9. `curl https://<distribution>/passport/<public_id>` → `200` and renders the published projection only.

**Evidenced 2026-11-29** against `029678959482`, by command rather than by intention:

| Item | Command | Output |
| --- | --- | --- |
| 1 | `aws s3api get-public-access-block --bucket aiforgeiq-docs-029678959482-us-east-2-b` | all four `true` |
| 3 | `aws s3api get-bucket-encryption --bucket …` | `SSEAlgorithm: AES256`, SSE-C blocked |
| 8 (direct to API Gateway) | `curl $URL/api/health` | `200 {"status":"ok"}` |
| 8 (negative, direct) | `curl -o /dev/null -w '%{http_code}' $URL/api/dashboard` | `401` |
| 8 (through CloudFront) | `curl https://d3shv1r8etvbar.cloudfront.net/api/health` | `200 {"status":"ok"}` |
| 8 (negative, through CloudFront) | `curl -o /dev/null -w '%{http_code}' https://d3shv1r8etvbar.cloudfront.net/api/dashboard` | `401` |
| 9 (shell half) | `curl -o /dev/null -w '%{http_code}' https://d3shv1r8etvbar.cloudfront.net/passport/not-a-real-id` | `200` — the rewrite serves the shell; the published projection still needs a real `public_id` |
| SPA fallback | `curl -o /dev/null -w '%{http_code}' https://d3shv1r8etvbar.cloudfront.net/evidence/` | `200` |

Items 2, 4, 5, 6 and 7 need a document in the bucket and the ingest function, and item 9 needs a passport published through the deployed stack, so they are listed as checks, not results.

---

## 13. Limits and cost (planning figures)

| Line | Value |
| --- | --- |
| API Gateway HTTP API | $1.00/M requests → **≈$0.10/month** at 100k |
| CloudFront | inside the free tier at this volume → **$0** |
| S3 | pennies at demo volume; a few GB and 500 documents/month |
| Lambda | cents (2 functions, low concurrency) |
| Supabase | $0 free tier / $25 Pro |

Fixed ceilings worth knowing: Lambda synchronous payload **6 MB** (10 MB at API Gateway) — irrelevant because uploads bypass both; API Gateway integration timeout **30 s**; CloudFront origin response timeout **60 s**; zip deployment **250 MB unzipped**.

---

## 14. Continuous deployment (GitHub Actions)

`ci.yml` and `story.yml` answer "is this change good"; `.github/workflows/deploy.yml` answers "put it in front of users". They are deliberately separate files: a red CI must never be able to deploy, so `deploy.yml` is `workflow_dispatch` only, refuses any ref other than `main` (no override — merge first, then deploy), and holds its own concurrency group.

**Authentication is GitHub OIDC, not access keys.** The workflow requests `id-token: write` and assumes an IAM role, so the repository holds exactly one secret and there is no long-lived key to rotate or leak. `scripts/create_github_oidc_role.sh` creates the provider (if absent) and the role, whose trust policy names one repository, one branch and the `sts.amazonaws.com` audience — a token from a fork or a feature branch assumes nothing. The role's inline policy is only what the scripts call: list/read/write/delete on the web bucket, `s3:PutObject` **and `s3:GetObject`** under the documents bucket's `deploy/` prefix, `CreateInvalidation` on one distribution, and `UpdateFunctionCode` on the two functions. The read permission is not for the workflow's own upload: `lambda update-function-code --s3-bucket` validates the **caller's** access to the object it is told to load, and denies with an S3 `AccessDenied` that names the zip rather than the missing permission.

**The `sub` claim carries numeric ids.** GitHub issues `repo:<owner>@<ownerId>/<repo>@<repoId>:ref:refs/heads/<branch>`, so a trust policy matching only `repo:<owner>/<repo>:ref:refs/heads/main` never matches — the failure is `Not authorized to perform sts:AssumeRoleWithWebIdentity` even though the policy reads correctly. `scripts/create_github_oidc_role.sh` therefore writes **both** forms into one `StringEquals` list (AWS ORs an array), and accepts `OWNER_ID`/`REPO_ID` to pin the ids exactly; without them it trusts any id under this repository's name, which no other owner can hold. The exact strings are visible in a `workflow_dispatch` run's token — that is what the temporary claims probe was for.

**Repository configuration** (Settings → Secrets and variables → Actions):

| Kind | Name | Value |
| --- | --- | --- |
| secret | `AWS_ROLE_ARN` | `arn:aws:iam::<account>:role/aiforgeiq-github-deploy` |
| variable | `AWS_REGION` | `us-east-2` |
| variable | `DOCS_BUCKET` | `aiforgeiq-docs-<account>-us-east-2-b` |
| variable | `FRONTEND_BUCKET` | `aiforgeiq-web-<account>-us-east-2` |
| variable | `DISTRIBUTION_ID` | the CloudFront distribution id |
| variable | `API_FUNCTION` | `aiforgeiq-api` |
| variable | `INGEST_FUNCTION` | `aiforgeiq-ingest` |
| variable | `DISTRIBUTION_DOMAIN` | `d3shv1r8etvbar.cloudfront.net`, no scheme — the host the post-deploy smoke test curls |
| variable | `NEXT_PUBLIC_SUPABASE_URL` | the project URL, **inlined into the bundle at build time** |
| variable | `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | the publishable key, inlined the same way; public by design (`lib/supabase.ts`), so a variable and not a secret |

Only `AWS_ROLE_ARN` is a secret; the rest are names, which is why they are variables and stay readable in the UI. No database URL, no service-role key and no AWS access key belongs in GitHub: the Lambda functions already hold their environment, and a deploy only replaces code.

The two `NEXT_PUBLIC_*` entries are there for a **build-time** reason, not an operational one. Next inlines them into the export, so the workflow must hold the Supabase URL and publishable key or it builds a site with no sign-in against an API running `TENANCY_MODE=enforced` — every call answers 401 and nothing on the page explains why. `scripts/build_frontend.sh` takes both and, under `REQUIRE_AUTH=1`, fails the build when either is missing; passing them explicitly also stops a stale value in a developer's `.env.local` from winning, which is exactly what baked `localhost:8000` into a deployable build (D-093).

**The workflow runs the same scripts a developer runs**, so CI and a workstation cannot drift: `scripts/build_frontend.sh` (builds with a same-origin API base and fails if `localhost:8000` survives — D-093), `scripts/deploy_frontend.sh` (account guard, split cache headers, `/*` invalidation — D-089/D-091), and `scripts/build_lambda_packages.sh` (the §8 recipe with its assertions — D-090). Nothing in the workflow re-implements a step; the only inline bash is the per-function update loop, because "which function" is the one thing the input chooses.

Deploying code does not publish a passport and does not change any Lambda configuration: the environment lives in the console, and publication stays a human action in the product (AT-013/AT-016). A CD run therefore cannot make anything public on its own.

**The export reports its own build, and a release can move an alias (D-101).** `scripts/build_frontend.sh` inlines `NEXT_PUBLIC_BUILD_SHA` and writes `frontend/out/version.json`; `frontend/components/BuildWatcher.tsx` reloads an open tab when `/version.json` reports a newer build (once per build, and never under `next dev`), and `scripts/deploy_frontend.sh` revalidates `version.json` with the HTML and polls the distribution until the edge serves the build it just uploaded — failing if it does not. On the API side, setting the repository variable `API_ALIAS` (e.g. `live`) makes the deploy publish an immutable version and move that alias to it, so a rollback is `update-alias` rather than a rebuild; without it the `$LATEST` behaviour and the D-100 convergence gate are unchanged. Moving the alias into the request path is a one-time infrastructure step, **in this order** (the permission and the repoint both name an alias that must already exist): (1) re-run `scripts/create_github_oidc_role.sh` so the deploy role may publish versions and manage aliases; (2) set the repository variable `API_ALIAS=live`; (3) run one `Deploy` (target `api`), which publishes a version and creates `live`; (4) `aws lambda add-permission --function-name aiforgeiq-api --region us-east-2 --qualifier live --statement-id apigw-live --action lambda:InvokeFunction --principal apigateway.amazonaws.com`; (5) point the HTTP API's Lambda integration URI at `…:function:aiforgeiq-api:live/invocations`. Only step 5 changes which code serves requests, and until it is done the deploy's alias work is inert.

**A deploy finishes only when the new build is the one answering (D-100).** `update-function-code` returns before every execution environment has turned over, so a warm container can keep serving the previous build while `/api/health` happily answers `200` from either version — that is how a deploy went green while the dashboard answered `401` on every call. `scripts/build_lambda_packages.sh` therefore stamps `aiforgeiq_build.py` (`BUILD_SHA`, defaulting to `git rev-parse HEAD`) into each package, `/api/health` reports `{status, build, auth: {tenancy, provider}}`, and the workflow polls the distribution for up to four minutes until `build` equals `$GITHUB_SHA`. It then refuses a health body whose `provider` is not `configured` (a signed-in call would 401) and an operator route that does not answer `401` without a token. A run that cannot reach that state fails with the last health body printed, instead of reporting success for a site nobody can sign in to.

### One-time setup vs every deploy

**None of the alias steps are per-deploy.** They are one-time for this account/repository, or once when a capability is added; a normal release needs no console work at all.

| Done once | When it would be touched again |
| --- | --- |
| OIDC provider + deploy role (`scripts/create_github_oidc_role.sh`) | only when the role's permissions change (as they did for alias support, D-101) |
| Repository secret/variables (`AWS_ROLE_ARN`, buckets, distribution, `API_ALIAS`) | only when the infrastructure changes |
| Alias `live`, `add-permission --qualifier live`, API Gateway URI → alias | once, after the first alias deploy; never again |

**Every release is: merge to `main`, then run the workflow.**

1. Merge the change (CI must be green; `deploy.yml` refuses any ref other than `main`).
2. Actions → **Deploy** → *Run workflow*, target `all` (or `frontend`, `api`, `ingest`). Equivalent: `gh workflow run Deploy -f target=all`.
3. That is the whole procedure. The run builds and stamps both packages, builds the export with `/version.json`, uploads and invalidates, publishes a Lambda version and moves `live`, then refuses to finish until `/api/health` reports **that commit** with `provider=configured`, and an unauthenticated operator route answers `401`. A run that cannot reach that state fails, prints the live health body, and — when `API_ALIAS` is set — moves the alias back to the version that was serving before it started (D-102).

No console editing, no manual cache invalidation, no version bump, no `add-permission`, no integration edits.

**Verify a release (optional, two lines).**

```
curl -s https://<domain>/api/health   | jq -r .build
curl -s https://<domain>/version.json | jq -r .build
```

Both should equal `git rev-parse HEAD` on `main`. An open tab compares the same two ids itself and reloads once when they differ (D-101), so nobody has to be told to hard-refresh.

**Rollback.**

- **API, after the alias is in the request path — automatic (D-102):** the deploy records the alias's version before shifting it, and if the convergence or auth gate then fails it moves `live` back itself, polls `/api/health` until the edge stops reporting the failed commit, and writes a "Rolled back" block into the run summary. A red run therefore leaves the previous version serving without anyone acting. The manual form, for a rollback the workflow cannot know about, is `aws lambda update-alias --function-name aiforgeiq-api --name live --function-version <previous>` — seconds, no rebuild, no console. If a run created the alias for the first time, there is no previous version and the step refuses to delete it (that would break a repointed integration); it prints the exact `update-alias` to use instead.
- **API, before that repoint (traffic still on `$LATEST`):** revert the commit and run **Deploy** again; the convergence gate turns a broken release red instead of green, so it cannot be mistaken for success.
- **Frontend:** revert and run **Deploy**; `_next/static` is content-hashed and immutable, so the previous export is fully restorable, and HTML/`version.json` are revalidated on every request.

A release is never fixed by hand-editing the bucket or a Lambda in the console — those changes are invisible to the next deploy and to the gate.
