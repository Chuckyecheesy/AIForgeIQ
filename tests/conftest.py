import os
import sys
from pathlib import Path

import fpdf.fpdf as _fpdf_module
from fpdf.enums import XPos as _XPos, YPos as _YPos
import http.server as _http_server
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# fpdf2's multi_cell leaves the cursor at the right edge (new_x=RIGHT), so the
# fixture generator's repeated multi_cell(0, ...) calls fail; force new_x=LMARGIN.
_orig_multi_cell = _fpdf_module.FPDF.multi_cell


def _multi_cell_patched(self, w=0, h=None, text="", *args, **kwargs):
    kwargs.setdefault("new_x", _XPos.LMARGIN)
    kwargs.setdefault("new_y", _YPos.NEXT)
    return _orig_multi_cell(self, w=w, h=h, text=text, *args, **kwargs)


_fpdf_module.FPDF.multi_cell = _multi_cell_patched

# Python's SimpleHTTPRequestHandler ignores a directory set as a class attribute
# when constructed with three arguments; honour it so the mock webpage server
# serves the fixture directory.
_orig_handler_init = _http_server.SimpleHTTPRequestHandler.__init__


def _handler_init_patched(self, request, client_address, server, directory=None):
    if directory is None:
        directory = getattr(self, "directory", None) or os.getcwd()
    self.directory = directory
    _http_server.BaseHTTPRequestHandler.__init__(self, request, client_address, server)


_http_server.SimpleHTTPRequestHandler.__init__ = _handler_init_patched


def _truncate_postgres(url: str) -> None:
    """Empty a shared Postgres database between tests.

    SQLite gets a fresh file per test; a Postgres run reuses one database, so
    the rows have to go. ``alembic_version`` is kept, which makes the next
    ``upgrade_to_head`` a version read rather than a rebuild.
    """
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            names = [
                row[0]
                for row in connection.execute(
                    text(
                        "select tablename from pg_tables "
                        "where schemaname = 'public' and tablename <> 'alembic_version'"
                    )
                )
            ]
            if names:
                quoted = ", ".join(f'"{name}"' for name in names)
                connection.execute(text(f"TRUNCATE {quoted} RESTART IDENTITY CASCADE"))
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def _default_database_and_upload_dirs(tmp_path, monkeypatch):
    if "DATABASE_PATH" not in os.environ:
        monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "db.sqlite"))
    if "UPLOAD_DIR" not in os.environ:
        monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    # The suite builds every database with the migration chain, exactly like a
    # deploy: startup checks the schema and no longer creates tables (D-059).
    from backend.app.schema import upgrade_to_head

    postgres_url = os.environ.get("TEST_POSTGRES_URL")
    if postgres_url:
        # Opt-in Postgres run: the same suite and the same migration chain, over
        # one shared database emptied between tests. Unset means SQLite, which is
        # what every default run and credential-free CI uses.
        # Settings treats an exported DATABASE_PATH as an explicit SQLite
        # request, so it must be absent for the opt-in Postgres run.
        monkeypatch.delenv("DATABASE_PATH", raising=False)
        monkeypatch.setenv("DATABASE_URL", postgres_url)
        upgrade_to_head(database_url=postgres_url)
    else:
        upgrade_to_head(os.environ["DATABASE_PATH"])

    yield

    if postgres_url:
        _truncate_postgres(postgres_url)


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("WEB_RESEARCH_", "NIMBLE_")):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("LLM_PROFILE", "mock")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:3000")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "db.sqlite"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    from backend.app.schema import upgrade_to_head

    upgrade_to_head(os.environ["DATABASE_PATH"])
    return tmp_path
