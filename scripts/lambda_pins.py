"""Compute a Lambda's pinned requirement set as the closure of backend/uv.lock.

The package sets used to be written out by hand, one name at a time. That is
wrong in a way that only shows up at runtime: `psycopg[binary]` is one name in
`pyproject.toml` but two distributions, and `pyjwt[crypto]` needs
`cryptography`. A name-by-name list quietly ships `psycopg` without
`psycopg-binary` — no libpq in the Lambda image, so every database call fails —
and the build stays green because nothing it checks imports libpq.

So the set is derived instead of remembered: start from the packages a function
actually needs, follow the lock's own dependency and optional-dependency edges
(including any extras named in the seed), and pin exactly what comes out. What
is installed is then what `uv run pytest` resolves locally, which is the point.

    python3 scripts/lambda_pins.py backend/uv.lock /tmp/req_api.txt \
        fastapi sqlalchemy "psycopg[binary]" "pyjwt[crypto]" "qrcode[pil]"

Writes `name==version` lines, sorted, to the output path.
"""

from __future__ import annotations

import re
import sys
import tomllib
from collections import deque
from pathlib import Path

SEED = re.compile(r"^(?P<name>[A-Za-z0-9._-]+)(?:\[(?P<extras>[^\]]*)\])?$")

# Never shipped to Lambda, whatever asks for it (D-088: the deployed package is
# BM25-only; Chroma is what the local vector path uses).
BANNED = {"chromadb"}


def parse_seed(spec: str) -> tuple[str, set[str]]:
    match = SEED.match(spec.strip())
    if not match:
        raise SystemExit(f"cannot read seed requirement {spec!r}")
    extras = {e.strip() for e in (match.group("extras") or "").split(",") if e.strip()}
    return match.group("name"), extras


def resolve(packages: dict[str, dict], seeds: list[str]) -> list[str]:
    """Return every distribution reachable from the seeds, extras included."""
    base_done: set[str] = set()
    extras_done: dict[str, set[str]] = {}
    extras_wanted: dict[str, set[str]] = {}
    queue: deque[str] = deque()

    for spec in seeds:
        name, extras = parse_seed(spec)
        extras_wanted.setdefault(name, set()).update(extras)
        queue.append(name)

    while queue:
        name = queue.popleft()
        if name not in packages:
            raise SystemExit(f"{name} is not in the lockfile — wrong name, or not a dependency")
        if name not in base_done:
            base_done.add(name)
            queue.extend(dep["name"] for dep in packages[name].get("dependencies", []))
        pending = extras_wanted.get(name, set()) - extras_done.get(name, set())
        for extra in sorted(pending):
            extras_done.setdefault(name, set()).add(extra)
            optional = packages[name].get("optional-dependencies", {})
            if extra not in optional:
                raise SystemExit(f"{name} has no extra named {extra!r} in the lockfile")
            queue.extend(dep["name"] for dep in optional[extra])

    leaked = sorted(base_done & BANNED)
    if leaked:
        raise SystemExit(f"{', '.join(leaked)} reached the closure; the deploy is BM25-only (D-088)")
    return sorted(base_done)


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print(__doc__, file=sys.stderr)
        return 2
    lock_path, out_path = Path(argv[1]), Path(argv[2])
    with lock_path.open("rb") as handle:
        lock = tomllib.load(handle)
    packages = {pkg["name"]: pkg for pkg in lock["package"]}

    names = resolve(packages, argv[3:])
    lines = [f"{name}=={packages[name]['version']}" for name in names]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{out_path.name}: {len(lines)} pinned distributions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
