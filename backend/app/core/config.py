from pathlib import Path

from pydantic import Field, SecretStr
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
