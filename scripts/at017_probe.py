#!/usr/bin/env python
"""AT-017 probe — two real sessions, one cross-tenant matrix, pasteable rows.

Run it against the enforced backend with an access token from an account in each
tenant:

    AT017_TOKEN_A='<tenant 1 access token>' \
    AT017_TOKEN_B='<tenant 2 access token>' \
    uv run --project backend python scripts/at017_probe.py

Tokens come from the environment only: never an argument, never printed, never
written to disk. The default target is the loopback backend; a non-loopback host
needs ``--allow-remote`` so this cannot be aimed at production by accident.

Every row is a request the probe makes and the status the server must answer:
each tenant asks for the other tenant's rows by id and must be told they do not
exist. The one mutating request is a role refusal — a reviewer's publish (or a
read-only recalculation) must come back 403 and write nothing; if it succeeds,
the row fails, which is the finding.

Rows gate on isolation, never on retrieval quality: whether a search *ranks* a
document in its top results is the RAG evaluation's question, so the row that
looks for a tenant's own title reports what came back without failing over it.

Exit codes: 0 every row passed (skips allowed), 1 a row failed, 2 the probe
could not run (missing environment, dead token, one tenant on both sides).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import quote, urlparse

TIMEOUT = 15.0
LOOPBACK = {"127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1"}
DEFAULT_BASE_URL = "http://127.0.0.1:8011"


@dataclass
class Row:
    verdict: str  # PASS | FAIL | SKIP
    direction: str
    family: str
    call: str
    expected: str
    got: str
    detail: str = ""


@dataclass
class Probe:
    base_url: str
    rows: list[Row] = field(default_factory=list)

    def row(self, verdict, direction, family, call, expected, got, detail="") -> None:
        self.rows.append(Row(verdict, direction, family, call, str(expected), str(got), detail))

    def status(self, label, token, family, path, expect, detail="") -> int:
        """A GET whose only assertion is the status code."""
        status, _ = call(self.base_url, path, token)
        self.row("PASS" if status == expect else "FAIL", label, family, f"GET {path}", expect, status, detail)
        return status

    @property
    def failures(self) -> list[Row]:
        return [row for row in self.rows if row.verdict == "FAIL"]


class HttpError(RuntimeError):
    pass


def call(base_url: str, path: str, token: str, method: str = "GET", payload=None):
    """One request; returns ``(status, body)`` with the body decoded when JSON."""
    request = urllib.request.Request(
        f"{base_url}{path}",
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if payload is not None else {}),
        },
        data=json.dumps(payload).encode() if payload is not None else None,
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:  # 4xx/5xx: the answer is the point
        status, raw = error.code, error.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise HttpError(f"{method} {path} could not be sent: {error}") from error
    try:
        return status, json.loads(raw.decode() or "null")
    except (ValueError, UnicodeDecodeError):
        return status, raw.decode(errors="replace")


def jwt_claims(token: str) -> dict:
    """The unverified payload of a JWT, for a readable expiry line only."""
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    body = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(body))
    except (ValueError, TypeError):
        return {}


def describe_token(label: str, token: str) -> str:
    claims = jwt_claims(token)
    subject = str(claims.get("sub") or "")[:8]
    expires = claims.get("exp")
    if not isinstance(expires, (int, float)):
        return f"{label}: subject {subject or '?'} (no readable expiry)"
    remaining = int(expires - time.time())
    if remaining <= 0:
        return f"{label}: subject {subject} · token expired {abs(remaining) // 60} min ago"
    return f"{label}: subject {subject} · token expires in {remaining // 60} min"


def preflight(base_url: str, token: str, label: str) -> list[dict]:
    """The session's own products — its tenant, as the server resolved it."""
    status, body = call(base_url, "/api/dashboard", token)
    if status == 401:
        raise HttpError(
            f"{label}'s token was refused (401): it is expired, from another project, "
            "or the API is not in enforced tenancy mode"
        )
    if status != 200:
        raise HttpError(f"{label}: GET /api/dashboard answered {status}: {str(body)[:200]}")
    products = (body or {}).get("products") or []
    if not products:
        raise HttpError(f"{label}: this account owns no product, so it cannot exercise the gate")
    return products


def documents(base_url: str, token: str) -> list[dict]:
    status, body = call(base_url, "/api/documents", token)
    return ((body or {}).get("documents") or []) if status == 200 else []


def version_ids(docs: list[dict]) -> set[int]:
    return {
        int(version["id"])
        for document in docs
        for version in document.get("versions") or []
        if version.get("id") is not None
    }


def tenant_prefix(key: str) -> str:
    """An object key is ``{tenant}/{version}_{file}`` or ``research/{tenant}/…``."""
    parts = (key or "").split("/")
    if not parts or not parts[0]:
        return ""
    return parts[1] if parts[0] == "research" and len(parts) > 1 else parts[0]


def events_for(base_url: str, token: str, product_id: int) -> list[dict]:
    status, body = call(base_url, f"/api/change-events?product_id={product_id}", token)
    return ((body or {}).get("change_events") or []) if status == 200 else []


def claim_count(probe: Probe, label: str, token: str, product_id: int) -> None:
    path = f"/api/products/{product_id}/claims"
    status, body = call(probe.base_url, path, token)
    count = len((body or {}).get("claims") or []) if status == 200 else 0
    probe.row("PASS" if status == 200 and count else "FAIL", label, "claims", f"GET {path}", 200, status, f"{count} claim(s)")


def probe_retrieval(probe: Probe, token_a: str, token_b: str, product_a: int, product_b: int) -> None:
    """Scoped queries are refused; an unscoped one must not reach the other tenant."""
    probe.status("A→B", token_a, "retrieval", f"/api/search?q=aluminium&product_id={product_b}", 404)
    probe.status("B→A", token_b, "retrieval", f"/api/search?q=aluminium&product_id={product_a}", 404)

    titles_b = [str(document.get("title") or "") for document in documents(probe.base_url, token_b)]
    title_b = max((title for title in titles_b if title), key=len, default="")
    if not title_b:
        probe.row("SKIP", "A↔B", "retrieval", "GET /api/search?q=<B's document title>", 200, "-", "B lists no titled document")
        return
    query = quote(title_b, safe="")

    status, body = call(probe.base_url, f"/api/search?q={query}", token_a)
    leaked = title_b.lower() in json.dumps(body or {}).lower()
    probe.row(
        "PASS" if status == 200 and not leaked else "FAIL",
        "A·unscoped",
        "retrieval",
        "GET /api/search?q=<B's document title>",
        200,
        status,
        "no B title in A's results" if not leaked else f"leaked {title_b!r}",
    )

    # Ranking is not an isolation property: the row asserts only that the call
    # answers for its own tenant, and reports whether its own title surfaced.
    status, body = call(probe.base_url, f"/api/search?q={query}", token_b)
    ranked = title_b.lower() in json.dumps(body or {}).lower()
    probe.row(
        "PASS" if status == 200 else "FAIL",
        "B·unscoped",
        "retrieval",
        "GET /api/search?q=<own document title>",
        200,
        status,
        "own title returned" if ranked else "answered; own title not in these results (ranking, not isolation)",
    )


def probe_shapes(probe: Probe, token_a: str, token_b: str) -> None:
    """Document lists and object keys, which carry no per-id endpoint of their own."""
    docs_a = documents(probe.base_url, token_a)
    docs_b = documents(probe.base_url, token_b)
    ids_a, ids_b = version_ids(docs_a), version_ids(docs_b)
    probe.row(
        "PASS" if ids_a and not (ids_a & ids_b) else "FAIL",
        "A↔B",
        "documents",
        "GET /api/documents (both)",
        "disjoint",
        f"{len(ids_a)} vs {len(ids_b)}",
        "no shared version id",
    )
    prefixes_a = {
        tenant_prefix(version.get("storage_key") or "")
        for document in docs_a
        for version in document.get("versions") or []
    }
    prefixes_b = {
        tenant_prefix(version.get("storage_key") or "")
        for document in docs_b
        for version in document.get("versions") or []
    }
    probe.row(
        "PASS"
        if len(prefixes_a) == 1
        and len(prefixes_b) == 1
        and "" not in prefixes_a | prefixes_b
        and not (prefixes_a & prefixes_b)
        else "FAIL",
        "A↔B",
        "objects",
        "storage keys in GET /api/documents",
        "one prefix each",
        f"A {sorted(prefixes_a)} · B {sorted(prefixes_b)}",
        "prefixes differ",
    )


def probe_passport(probe: Probe, products_a: list[dict], products_b: list[dict], token_a: str, token_b: str) -> None:
    product_a, product_b = int(products_a[0]["id"]), int(products_b[0]["id"])
    probe.status("A→B", token_a, "passport", f"/api/products/{product_b}/passport", 404)
    probe.status("B→A", token_b, "passport", f"/api/products/{product_a}/passport", 404)

    for label, token, product, public_id in (
        ("A·own", token_a, product_a, products_a[0].get("public_id")),
        ("B·own", token_b, product_b, products_b[0].get("public_id")),
    ):
        if not public_id:
            probe.row("SKIP", label, "passport", f"GET /api/products/{product}/passport", 200, "-", "not published yet")
            continue
        probe.status(label, token, "passport", f"/api/products/{product}/passport", 200, f"public_id {public_id}")

    # The buyer URL is public by design (D-068): the other tenant reading it is
    # correct behaviour, recorded so the row is not mistaken later for a leak.
    for label, token, public_id in (
        ("A·public", token_a, products_b[0].get("public_id")),
        ("B·public", token_b, products_a[0].get("public_id")),
    ):
        if public_id:
            probe.status(label, token, "passport", f"/api/passport/{public_id}", 200, "public contract, by design")


def probe_change_events(probe: Probe, token_a: str, token_b: str, product_a: int, product_b: int) -> None:
    events_a = events_for(probe.base_url, token_a, product_a)
    events_b = events_for(probe.base_url, token_b, product_b)
    for label, token, other_events in (("A→B", token_a, events_b), ("B→A", token_b, events_a)):
        if not other_events:
            probe.row("SKIP", label, "change event", "GET /api/change-events/<other id>", 404, "-", "the other tenant has no event")
            continue
        event_id = int(other_events[0]["id"])
        probe.status(label, token, "change event", f"/api/change-events/{event_id}", 404)
    probe.row(
        "PASS" if events_a and events_b else "FAIL",
        "A·B own",
        "change event",
        "GET /api/change-events?product_id=<own>",
        "both non-empty",
        f"A {len(events_a)} · B {len(events_b)}",
        "each tenant sees its own events",
    )


def probe_roles(probe: Probe, label: str, role: str, token: str, product_id: int) -> None:
    """A declared role must be refused the mutation it does not hold."""
    refusals = {
        "reviewer": ("passport/publish", "reviewer may not publish"),
        "read-only": ("recalculate", "read-only may not recalculate"),
    }
    if role in refusals:
        action, detail = refusals[role]
        status, _ = call(
            probe.base_url,
            f"/api/products/{product_id}/{action}",
            token,
            method="POST",
            payload={},
        )
        probe.row(
            "PASS" if status == 403 else "FAIL",
            f"{label}·role",
            "roles",
            f"POST /api/products/{product_id}/{action}",
            403,
            status,
            detail,
        )
        return
    probe.row(
        "SKIP",
        f"{label}·role",
        "roles",
        "publish/recalculate refusal",
        "403",
        "-",
        f"role {role or 'undeclared'}: declare AT017_ROLE_{label}=reviewer|read-only to assert a refusal",
    )


def probe_tenant(probe: Probe, products_a: list[dict], products_b: list[dict], token_a: str, token_b: str) -> None:
    """A wins every "own" row and is refused every row that names B, and back."""
    product_a, product_b = int(products_a[0]["id"]), int(products_b[0]["id"])

    probe.status("A·own", token_a, "product", f"/api/products/{product_a}", 200)
    probe.status("A→B", token_a, "product", f"/api/products/{product_b}", 404)
    probe.status("B·own", token_b, "product", f"/api/products/{product_b}", 200)
    probe.status("B→A", token_b, "product", f"/api/products/{product_a}", 404)

    claim_count(probe, "A·own", token_a, product_a)
    probe.status("A→B", token_a, "claims", f"/api/products/{product_b}/claims", 404)
    claim_count(probe, "B·own", token_b, product_b)
    probe.status("B→A", token_b, "claims", f"/api/products/{product_a}/claims", 404)

    probe.status("A→B", token_a, "evidence", f"/api/evidence?product_id={product_b}", 404)
    probe.status("B→A", token_b, "evidence", f"/api/evidence?product_id={product_a}", 404)

    probe_retrieval(probe, token_a, token_b, product_a, product_b)
    probe_shapes(probe, token_a, token_b)
    probe_passport(probe, products_a, products_b, token_a, token_b)
    probe_change_events(probe, token_a, token_b, product_a, product_b)


def print_rows(probe: Probe) -> None:
    header = f"{'RESULT':<6} {'DIRECTION':<10} {'FAMILY':<14} {'CALL':<58} {'EXPECT':<8} {'GOT':<5} DETAIL"
    print(header)
    print("-" * len(header))
    for row in probe.rows:
        print(
            f"{row.verdict:<6} {row.direction:<10} {row.family:<14} {row.call:<58} "
            f"{row.expected:<8} {row.got:<5} {row.detail}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=os.environ.get("AT017_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="permit a non-loopback target (never point this at production)",
    )
    options = parser.parse_args()

    base_url = options.base_url.rstrip("/")
    if (urlparse(base_url).hostname or "") not in LOOPBACK and not options.allow_remote:
        print(f"refused: {base_url} is not loopback; pass --allow-remote to override", file=sys.stderr)
        return 2

    token_a = os.environ.get("AT017_TOKEN_A", "").strip()
    token_b = os.environ.get("AT017_TOKEN_B", "").strip()
    if not token_a or not token_b:
        print(
            "missing AT017_TOKEN_A / AT017_TOKEN_B: sign in as one account per tenant "
            "and export each session's access token",
            file=sys.stderr,
        )
        return 2

    print("== AT-017 probe ==")
    print(f"target {base_url}")
    print(describe_token("A", token_a))
    print(describe_token("B", token_b))

    try:
        products_a = preflight(base_url, token_a, "A")
        products_b = preflight(base_url, token_b, "B")
    except HttpError as error:
        print(f"cannot run: {error}", file=sys.stderr)
        return 2

    ids_a = {int(product["id"]) for product in products_a}
    ids_b = {int(product["id"]) for product in products_b}
    print(f"tenant A products {sorted(ids_a)} · tenant B products {sorted(ids_b)}")
    if ids_a & ids_b:
        print(
            "cannot run: both tokens resolve to the same tenant — the matrix needs one "
            "account per tenant",
            file=sys.stderr,
        )
        return 2

    probe = Probe(base_url)
    probe_tenant(probe, products_a, products_b, token_a, token_b)
    probe_roles(probe, "A", os.environ.get("AT017_ROLE_A", "").strip(), token_a, int(products_a[0]["id"]))
    probe_roles(probe, "B", os.environ.get("AT017_ROLE_B", "").strip(), token_b, int(products_b[0]["id"]))

    print()
    print_rows(probe)
    passed = sum(1 for row in probe.rows if row.verdict == "PASS")
    skipped = sum(1 for row in probe.rows if row.verdict == "SKIP")
    failed = len(probe.failures)
    print()
    print("--- gate evidence ---")
    print(f"AT-017 probe · {base_url} · {passed} PASS · {failed} FAIL · {skipped} SKIP")
    print(f"tenant A products {sorted(ids_a)} · tenant B products {sorted(ids_b)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
