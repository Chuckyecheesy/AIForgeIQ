from pathlib import Path
from typing import Literal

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
    jev_profile: Literal["rule", "jev"] = "rule"
    rag_context_token_budget: int = 6000
    public_base_url: str = "http://localhost:3000"
    database_path: str = "data/db.sqlite"
    upload_dir: str = "data/uploads"

    @property
    def chroma_persist_dir(self) -> str:
        return str(Path(self.database_path).parent / "chroma")
