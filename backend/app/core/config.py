from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Read from environment variables first, then from the .env file at the repo root."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        extra="ignore",
        hide_input_in_errors=True,  # a rejected secret must not end up in the logs
    )

    database_url: SecretStr
    jwt_secret: SecretStr = Field(min_length=32)
    storage_dir: Path  # uploaded files; keep it outside the repository
    embedding_provider: Literal["fake", "voyage"] = "fake"  # fake: free, offline, no meaning
    voyage_api_key: SecretStr | None = None
    llm_provider: Literal["fake", "anthropic"] = "fake"
    anthropic_api_key: SecretStr | None = None

    @model_validator(mode="after")
    def _real_providers_need_a_key(self) -> Self:
        if self.embedding_provider == "voyage" and not self.voyage_api_key:
            raise ValueError("EMBEDDING_PROVIDER=voyage needs VOYAGE_API_KEY")
        if self.llm_provider == "anthropic" and not self.anthropic_api_key:
            raise ValueError("LLM_PROVIDER=anthropic needs ANTHROPIC_API_KEY")
        return self
