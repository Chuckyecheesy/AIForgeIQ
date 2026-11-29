import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Fields whose name says they hold a credential. Their value is replaced in
# every printed rendering of Settings; the attribute itself is untouched.
_SECRET_NAME_HINTS = ("password", "secret", "api_key", "token")
_URL_FIELDS = ("database_url", "migration_database_url")


def mask_credentials(value: str) -> str:
    """A connection string with its password replaced, so it can be printed.

    A URL's password is the part that must never reach a log line. Everything
    else about the URL stays readable, because knowing *which* database a process
    opened is what makes a log useful. A value that is not a URL with a password
    (a SQLite path, a host without userinfo) comes back unchanged.
    """
    if not isinstance(value, str) or "://" not in value:
        return value
    try:
        parts = urlsplit(value)
    except ValueError:
        return "<unparseable url>"
    if not parts.password:
        return value
    userinfo, _, hostport = parts.netloc.rpartition("@")
    user = userinfo.split(":", 1)[0]
    return urlunsplit(parts._replace(netloc=f"{user}:***@{hostport}"))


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
    # V1.0 packaging (D-088): `chroma` keeps V0's dense index; `off` serves
    # BM25-only and never imports chromadb, which is what brings the Lambda
    # package under the 250 MB unzipped limit. A Lambda container's /tmp cannot
    # hold a durable index, so `off` is the honest deployed mode until V1.3
    # stores vectors in Postgres. Unset keeps V0 behaviour for the suite and
    # scripts/demo.sh.
    vector_index: Literal["chroma", "off"] = "chroma"
    # V1.0 storage (D-085): a bucket name switches document bytes to private S3
    # and leaves UPLOAD_DIR unused; unset keeps V0's local tree, so the suite and
    # the LLM_PROFILE=off path still need no AWS account.
    s3_bucket: str | None = None
    # Optional: the S3 client's region. Unset uses the function's own region.
    s3_region: str | None = None
    # V1.0 presigned uploads (D-087): the largest file a request may declare, and
    # how long the browser's PUT URL lives. 25 MB is the planning-workload ceiling
    # and stays under nothing: the bytes never traverse the API.
    max_upload_bytes: int = 25 * 1024 * 1024
    presign_expires_seconds: int = 900
    # The ingest Lambda that a manual POST /process invokes asynchronously. Unset
    # keeps V1.2's local behaviour: the in-process consumer or backend.worker
    # drains the queue (D-087).
    ingest_function_name: str | None = None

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

    @property
    def database_target(self) -> str:
        """The database this process uses, safe to put in a log line.

        Scripts should print this rather than format their own message: a
        connection string is one careless ``print`` away from a credential in a
        log (D-080).
        """
        if self.database_url:
            return mask_credentials(self.database_url)
        return f"sqlite:///{self.database_path}"

    def __repr_args__(self):
        """Render credentials masked, in ``repr()`` and ``str()`` alike.

        Pydantic's default prints every field value, and ``DATABASE_URL`` is a
        connection string with the database password inside it — which is how a
        password once reached a seed log (D-080). The attributes and
        ``model_dump()`` are unchanged: the engine still receives the real URL.
        """
        for name, value in super().__repr_args__():
            if name in _URL_FIELDS and isinstance(value, str):
                value = mask_credentials(value)
            elif (
                isinstance(value, str)
                and value
                and any(hint in name for hint in _SECRET_NAME_HINTS)
            ):
                value = "***"
            yield name, value
