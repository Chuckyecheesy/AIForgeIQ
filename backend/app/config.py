from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_profile: Literal["mock", "openrouter", "off"] = "mock"
    jev_profile: Literal["rule", "jev"] = "rule"
    rag_context_token_budget: int = 6000
    public_base_url: str = "http://localhost:3000"
    database_path: str = "data/db.sqlite"
    upload_dir: str = "data/uploads"

    @property
    def chroma_persist_dir(self) -> str:
        return str(Path(self.database_path).parent / "chroma")
