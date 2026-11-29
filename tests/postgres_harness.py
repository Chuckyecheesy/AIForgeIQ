"""Refuse to empty a database nobody marked as disposable.

The Postgres run of this suite is opt-in through ``TEST_POSTGRES_URL``, and
``_truncate_postgres`` empties every table in ``public`` between tests. Pointed
at a project's real database that would delete a tenant's documents, evidence,
claims and published passports — silently, because a truncate succeeds quietly.

So the harness fails closed and fails early: an unmarked database aborts the
session before the first test can write a row or run a migration. Two ways to
mark one, both deliberate:

* give the database a name containing ``test`` — ``postgres_test``,
  ``aiforgeiq_test``, ``test_db``;
* or set ``TEST_POSTGRES_ALLOW_TRUNCATE=1`` for one run, when a differently
  named scratch database really is disposable.

The reason a name or an environment switch is acceptable here, rather than a
marker table: the harness must not have to write to a database before it knows
it may destroy it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

MARKER_ENV = "TEST_POSTGRES_ALLOW_TRUNCATE"
MARKER_WORD = "test"
_TRUTHY = {"1", "true", "yes", "on"}


class UnsafeDatabaseError(RuntimeError):
    """The URL is not marked as a test database, so it must not be emptied."""


def database_name(url: str) -> str:
    """The database (not the host, not the user) a URL points at."""
    path = (urlsplit(url).path or "").strip("/")
    if not path:
        return ""
    return path.split("/")[-1]


def check_test_database(url: str, environ: Mapping[str, str] | None = None) -> tuple[bool, str]:
    """Is this database explicitly a test one? Return the verdict and why."""
    environ = os.environ if environ is None else environ
    if (environ.get(MARKER_ENV) or "").strip().lower() in _TRUTHY:
        return True, f"{MARKER_ENV} is set for this run"
    name = database_name(url)
    if MARKER_WORD in name.lower():
        return True, f"database name {name!r} identifies it as a test database"
    return False, (
        f"database {name or '<unnamed>'!r} is not marked as a test database, and this "
        f"harness empties every table between tests. Use a database whose name contains "
        f"{MARKER_WORD!r} (for example postgres_test), or set {MARKER_ENV}=1 for this run "
        "if that scratch database is disposable."
    )


def assert_test_database(url: str, environ: Mapping[str, str] | None = None) -> None:
    """Raise unless the database is marked. The message never carries the URL."""
    allowed, reason = check_test_database(url, environ)
    if not allowed:
        raise UnsafeDatabaseError(reason)
