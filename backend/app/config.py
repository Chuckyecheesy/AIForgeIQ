import os
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_profile: Literal["mock", "openrouter", "off"] = "mock"
    # Optional generative provider (LLM_PROFILE=openrouter). Absent key = no
    # extraction (manual claim entry only), never a fabricated client.
    openrouter_api_key: str | None = None
    openrouter_model: str = "qwen/qwen3.8-27b"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_timeout_seconds: float = 120.0
    # Extraction is a transcription-shaped task: measured cheaper AND more
    # complete with reasoning off (D-021). Flip on for harder documents.
    openrouter_reasoning_enabled: bool = False
    rag_context_token_budget: int = 6000
    # Optional external web research (Nimbleway WebRouter). ``off`` (default)
    # never imports web_router and never opens a connection. Provider keys
    # (NIMBLE_API_KEY et al.) stay in the environment web_router reads itself —
    # they are never settings here and never logged.
    web_research_profile: Literal["off", "webrouter"] = "off"
    # Which WebRouter backend serves the run. ``auto`` follows WebRouter's
    # benchmark order and can rotate between keyless backends, so pinning this
    # (e.g. "nimble") is what makes a run's recorded provider reproducible.
    web_research_provider: str = "auto"
    web_research_max_results: int = 5
    web_research_timeout_seconds: float = 20.0
    web_research_chunk_chars: int = 4000
    # Durable processing jobs (V1.2, D-057). The in-app consumer keeps V0's
    # POST /process -> poll contract; JOBS_CONSUMER=false leaves the queue to
    # `python -m backend.worker`. The lease is generous because ingestion of a
    # large document can outlive a short one; expired leases are reclaimed.
    jobs_consumer: bool = True
    jobs_poll_seconds: float = 0.1
    jobs_max_attempts: int = 3
    jobs_lease_seconds: int = 1800
    # V1.1a tenancy (D-060). `demo` resolves the single seeded tenant and leaves
    # V0 behaviour unchanged; `enforced` refuses requests without a resolved
    # principal, which is what V1.1b turns on once a provider is chosen.
    tenancy_mode: Literal["demo", "enforced"] = "demo"
    # V1.1b: a Postgres URL (Supabase transaction pooler) supersedes the path
    # when set. Leaving it unset keeps V0's local-first SQLite default.
    database_url: str | None = None
    # Migrations use the session pooler (D-071); set this in CI and locally when
    # DATABASE_URL points at the transaction pooler.
    migration_database_url: str | None = None
    # V1.1b: the project URL whose JWKS verifies bearer tokens. Unset means no
    # provider is configured, so TENANCY_MODE=demo stays the local behaviour.
    supabase_url: str | None = None
    supabase_jwt_audience: str = "authenticated"
    public_base_url: str = "http://localhost:3000"
    database_path: str = "data/db.sqlite"
    upload_dir: str = "data/uploads"

    @model_validator(mode="after")
    def _explicit_path_wins(self):
        """A DATABASE_PATH exported by a script outranks a URL from ``.env``.

        ``demo.sh``, ``dev.sh`` and the test fixtures export a throwaway SQLite
        path on purpose. Without this, a developer who has ``DATABASE_URL`` in
        ``.env`` would have those scripts drive the remote database while their
        own assertions read the local file — the two halves of the run would
        disagree, which is exactly how the demo failed once.
        """
        if os.environ.get("DATABASE_PATH"):
            self.database_url = None
            self.migration_database_url = None
        return self

    @property
    def chroma_persist_dir(self) -> str:
        return str(Path(self.database_path).parent / "chroma")
