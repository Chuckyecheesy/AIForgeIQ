import os


def test_defaults(isolated_env):
    from backend.app.config import Settings

    settings = Settings()
    assert settings.llm_profile == "mock"
    assert settings.rag_context_token_budget == 6000
    assert settings.public_base_url == "http://localhost:3000"


def test_cors_origins_alias_loopback_spellings_only():
    from backend.app.main import cors_origins

    # The dashboard is opened as either loopback spelling in practice; both must
    # pass preflight, because a browser treats them as different origins.
    assert cors_origins("http://localhost:3000") == [
        "http://127.0.0.1:3000",
        "http://[::1]:3000",
        "http://localhost:3000",
    ]
    assert cors_origins("http://127.0.0.1:3000/") == cors_origins("http://localhost:3000")
    # A deployed origin is allowed exactly as configured, never widened.
    assert cors_origins("https://passports.example.com") == ["https://passports.example.com"]


def test_env_provided_paths_are_used(isolated_env):
    from backend.app.config import Settings

    settings = Settings()
    assert os.environ["DATABASE_PATH"] in str(settings.database_path)
    assert os.environ["UPLOAD_DIR"] in str(settings.upload_dir)


def test_default_paths_when_env_unset(isolated_env, monkeypatch):
    monkeypatch.delenv("DATABASE_PATH")
    monkeypatch.delenv("UPLOAD_DIR")
    from backend.app.config import Settings

    settings = Settings()
    assert str(settings.database_path).endswith("data/db.sqlite")
    assert str(settings.upload_dir).endswith("data/uploads")


def test_token_budget_is_env_overridable(isolated_env, monkeypatch):
    monkeypatch.setenv("RAG_CONTEXT_TOKEN_BUDGET", "1234")
    from backend.app.config import Settings

    assert Settings().rag_context_token_budget == 1234


def test_llm_profile_off_is_loadable(isolated_env, monkeypatch):
    monkeypatch.setenv("LLM_PROFILE", "off")
    from backend.app.config import Settings

    assert Settings().llm_profile == "off"


def test_no_credential_appears_in_a_printed_settings(isolated_env, monkeypatch):
    """A log line about settings must not carry the database password (D-080).

    ``repr()`` is what a logger, a traceback and a ``print(settings)`` produce,
    so every rendering path is checked against the one value that must never
    appear. The attributes themselves stay real: the engine connects with them.
    """
    password = "s3cret-Pass%40word"
    url = (
        "postgresql+psycopg://postgres.roxswlnlhqftvgwcjfdx:"
        f"{password}@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
    )
    migration_url = url.replace(":6543/", ":5432/")
    # DATABASE_PATH is what a script exports to mean "use SQLite"; an empty
    # value keeps the URL in play without pretending a local file exists.
    monkeypatch.setenv("DATABASE_PATH", "")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", migration_url)
    from backend.app.config import Settings

    settings = Settings()
    rendered = [repr(settings), str(settings), f"{settings}", settings.database_target]

    for text in rendered:
        assert password not in text
        assert "Pass%40word" not in text
    assert "postgres.roxswlnlhqftvgwcjfdx:***@aws-0-us-east-1.pooler.supabase.com" in repr(settings)
    # The credential is still there for the code that needs it.
    assert settings.database_url == url
    assert settings.migration_database_url == migration_url


def test_provider_api_key_is_masked_in_printed_settings(isolated_env, monkeypatch):
    key = "sk-or-v1-0123456789abcdef"
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    from backend.app.config import Settings

    settings = Settings()
    assert key not in repr(settings)
    assert key not in str(settings)
    assert "***" in repr(settings)
    assert settings.openrouter_api_key == key


def test_sqlite_target_is_printed_as_its_path(isolated_env):
    """Nothing to mask locally, and the line still says which file is used."""
    from backend.app.config import Settings

    settings = Settings()
    assert settings.database_target.startswith("sqlite:///")
    assert settings.database_target.endswith("db.sqlite")
