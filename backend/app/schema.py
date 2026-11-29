"""Apply the schema before an app starts (D-056, D-059).

Startup no longer creates tables: the schema is Alembic's. This helper is what the
test fixtures, ``scripts/dev.sh``, ``scripts/demo.sh`` and ``backend/seed.py`` call
before an app is created, so every environment runs the same chain a deploy does.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[1]


def upgrade_to_head(
    database_path: str | None = None, database_url: str | None = None
) -> None:
    """Bring ``database_path``/``database_url`` (or configuration) to head.

    The target is passed to ``migrations/env.py`` through the Alembic config
    rather than an environment variable, so callers never have to mutate the
    process environment to point a migration at a test database.
    """
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    if database_url is not None:
        config.attributes["database_url"] = database_url
    elif database_path is not None:
        config.attributes["database_path"] = database_path
    command.upgrade(config, "head")
