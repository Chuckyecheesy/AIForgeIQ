#!/usr/bin/env bash
# Build both Lambda packages from the frozen lock (specs/v1/lambda-s3-setup.md §8).
#
# This is the §8 recipe as a script, so CI and a workstation produce the same
# bytes and neither copies it by hand. Each function's requirement set is the
# dependency closure of `backend/uv.lock` from what that function actually needs
# (`scripts/lambda_pins.py`) — not a hand-kept list of names, which loses
# companion distributions like `psycopg-binary` and `cryptography`.
#
# Two sets, both without Chroma; ingest adds `pymupdf --no-deps` because its
# metadata pulls `onnxruntime` for a layout engine this parser never loads, and
# PyMuPDF 2.x ships that engine and its Markdown helpers inside the main wheel
# anyway (D-088).
#
# Asserts, not assumes: psycopg's metadata survives (D-090), the driver binary
# and `cryptography` are present, the banned packages are absent, and each
# package is under Lambda's 250 MB unzipped ceiling.
#
#   scripts/build_lambda_packages.sh            # → ~/Downloads/*.zip
#   OUT_DIR=/tmp/pkgs scripts/build_lambda_packages.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# The commit stamped into the package. `/api/health` reports it, and the deploy
# waits for the edge to serve exactly this build before it calls itself green
# (D-100) — `update-function-code` returns before every warm container has
# turned over.
BUILD_SHA="${BUILD_SHA:-$(git rev-parse HEAD 2>/dev/null || printf 'unknown')}"

PLATFORM="${PLATFORM:-x86_64-manylinux_2_28}"
PYVER="${PYVER:-3.13}"
OUT_DIR="${OUT_DIR:-$HOME/Downloads}"
LIMIT_KB=256000 # 250 MiB in KiB, Lambda's unzipped ceiling

# What each function imports. Extras are named exactly as `pyproject.toml` names
# them, so the closure pulls psycopg's binary driver and pyjwt's cryptography.
SEEDS="fastapi sqlalchemy pydantic pydantic-settings httpx python-multipart rank-bm25 psycopg[binary] pyjwt[crypto] mangum boto3 openpyxl alembic langgraph"
API_SEEDS="$SEEDS qrcode[pil] webrouter"
INGEST_SEEDS="$SEEDS" # no QR, no web router: the ingest function parses and indexes

# The pins helper reads the lock with tomllib (3.11+). macOS still ships a 3.9
# `python3`, so pick an interpreter that can actually parse TOML instead of
# failing with a bare ModuleNotFoundError.
PYBIN="${PYBIN:-}"
if [[ -z "$PYBIN" ]]; then
  for candidate in python3.13 python3.12 python3.11 backend/.venv/bin/python python3; do
    if "$candidate" -c 'import tomllib' 2>/dev/null; then
      PYBIN="$candidate"
      break
    fi
  done
fi
[[ -n "$PYBIN" ]] \
  || { echo "need Python 3.11+ (tomllib) on PATH, or set PYBIN" >&2; exit 1; }
printf 'python %s\n' "$("$PYBIN" -V 2>&1)"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aiforgeiq-lambda.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT_DIR"

printf 'platform %s · python %s\n' "$PLATFORM" "$PYVER"

# 1. Pins as a closure of the lock, so versions cannot drift from the suite CI
#    tests.
# shellcheck disable=SC2086 # the seed lists are word-split on purpose
"$PYBIN" scripts/lambda_pins.py backend/uv.lock "$WORK/req_api.txt" $API_SEEDS
# shellcheck disable=SC2086
"$PYBIN" scripts/lambda_pins.py backend/uv.lock "$WORK/req_ingest.txt" $INGEST_SEEDS

PYMUPDF_PIN="$("$PYBIN" - <<'PY'
import tomllib

with open("backend/uv.lock", "rb") as handle:
    lock = tomllib.load(handle)
print(next(f"{p['name']}=={p['version']}" for p in lock["package"] if p["name"] == "pymupdf"))
PY
)"
printf 'pymupdf pinned at %s (installed without dependencies)\n' "$PYMUPDF_PIN"

# 2. Wheels for Linux, never for the build host: a macOS wheel set is useless to
#    AL2023.
uv pip install --python-platform "$PLATFORM" --python-version "$PYVER" \
  --target "$WORK/api" --no-cache -r "$WORK/req_api.txt"
uv pip install --python-platform "$PLATFORM" --python-version "$PYVER" \
  --target "$WORK/ingest" --no-cache -r "$WORK/req_ingest.txt"
uv pip install --python-platform "$PLATFORM" --python-version "$PYVER" \
  --target "$WORK/ingest" --no-cache --no-deps "$PYMUPDF_PIN"

# 3. Code by name. `cp -r backend` would ship backend/.venv (631 MB), migrations,
#    seed.py and the caches.
for target in api ingest; do
  tar -cf - --exclude='__pycache__' handler.py backend/__init__.py backend/app \
    | tar -xf - -C "$WORK/$target"
  # Imported by `backend/app/main.py::_build_sha`; absent locally, where the
  # value is "local" and no deploy gate is reading it.
  printf 'BUILD_SHA = "%s"\n' "$BUILD_SHA" > "$WORK/$target/aiforgeiq_build.py"
done
printf 'build %s stamped into both packages\n' "$BUILD_SHA"

# 4. Strip metadata and the ONNX layout engine, but never psycopg's metadata
#    (D-090: without it psycopg reports 0.0.0.0 and SQLAlchemy refuses the DBAPI).
find "$WORK/api" "$WORK/ingest" -name '*.dist-info' ! -name 'psycopg*' \
  -prune -exec rm -rf {} +
# PyMuPDF 2.x ships the layout engine *and* the Markdown helpers inside the main
# wheel, so they arrive even with `--no-deps`; this parser uses `pymupdf`
# directly and loads neither (the layout engine wants ONNX runtime).
rm -rf "$WORK/ingest/pymupdf/layout" "$WORK/ingest/pymupdf4llm" "$WORK/ingest/pymupdf_layout"
# `zstandard` is langsmith's trace-compression codec. LangGraph's graph runtime
# imports nothing from it (measured: the plan/act/report graph compiles and runs
# with it uninstalled), and it costs 23 MB per package against the same 250 MB
# ceiling LangGraph just spent 50 MB of (D-100). Pruned, then asserted on Linux:
# `import langgraph.graph` is exactly what an investigation does.
for target in api ingest; do
  rm -rf "$WORK/$target/zstandard" "$WORK/$target/zstandard.py"
done

for target in api ingest; do
  PYTHONPATH="$WORK/$target" "$PYBIN" -S -c \
    "from importlib import metadata; print('$target psycopg', metadata.version('psycopg'))"
  # The two silent holes a name-based list left behind: without the driver's
  # binary there is no libpq in the image, and without cryptography RS256 token
  # verification raises at request time.
  for needed in psycopg_binary cryptography; do
    [[ -e "$WORK/$target/$needed" ]] \
      || { echo "$needed is missing from the $target package" >&2; exit 1; }
  done
done

# The pruned codec must stay pruned, and the graph must still import without it.
# Only on Linux: a workstation build has macOS wheels for pydantic-core and
# friends, so the same import there fails for a reason that has nothing to do
# with zstandard.
for target in api ingest; do
  [[ ! -e "$WORK/$target/zstandard" ]] \
    || { echo "zstandard is still in the $target package" >&2; exit 1; }
  if [[ "$(uname -s)" == "Linux" ]]; then
    PYTHONPATH="$WORK/$target" "$PYBIN" -S -c 'import langgraph.graph' \
      || { echo "langgraph does not import without zstandard in $target" >&2; exit 1; }
  fi
done

# Packages that must never appear: Chroma (D-088), and pymupdf's layout engine
# with its ONNX runtime.
for target in api ingest; do
  for banned in chromadb onnxruntime pymupdf4llm pymupdf_layout; do
    if [[ -e "$WORK/$target/$banned" ]]; then
      printf '%s leaked into the %s package (D-088)\n' "$banned" "$target" >&2
      exit 1
    fi
  done
done

# 5. Zip, then hold each archive to the ceiling it has to clear.
for target in api ingest; do
  kb="$(du -sk "$WORK/$target" | cut -f1)"
  printf '%-7s %s KB unzipped (%s files)\n' "$target" "$kb" "$(find "$WORK/$target" -type f | wc -l | tr -d ' ')"
  (( kb < LIMIT_KB )) || { echo "$target exceeds 250 MB unzipped" >&2; exit 1; }
  rm -f "$OUT_DIR/aiforgeiq-$target.zip"
  (cd "$WORK/$target" && zip -qr "$OUT_DIR/aiforgeiq-$target.zip" .)
done

printf 'wrote:\n'
ls -l "$OUT_DIR"/aiforgeiq-api.zip "$OUT_DIR"/aiforgeiq-ingest.zip | awk '{printf "  %s %s\n", $5, $9}'
