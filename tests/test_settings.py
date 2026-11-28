import os


def test_defaults(isolated_env):
    from backend.app.config import Settings

    settings = Settings()
    assert settings.llm_profile == "mock"
    assert settings.jev_profile == "rule"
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


def test_settings_load_with_entire_jev_family_absent(isolated_env):
    from backend.app.config import Settings

    settings = Settings()
    assert settings.jev_profile == "rule"
    assert not any("typesafe" in name.lower() for name in Settings.model_fields)


def test_llm_profile_off_is_loadable(isolated_env, monkeypatch):
    monkeypatch.setenv("LLM_PROFILE", "off")
    from backend.app.config import Settings

    assert Settings().llm_profile == "off"
