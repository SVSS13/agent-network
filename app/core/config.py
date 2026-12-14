from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Single validated configuration loader from .env. Fails fast on missing/empty secrets."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM provider
    llm_provider: str = Field(default="gemini", alias="LLM_PROVIDER")
    gemini_api_key: SecretStr = Field(..., alias="GEMINI_API_KEY")
    judge_model: str = Field(..., alias="JUDGE_MODEL")
    judge_fallback_model: str = Field(
        default="gemini-3.1-flash-lite", alias="JUDGE_FALLBACK_MODEL"
    )
    embed_model: str = Field(..., alias="EMBED_MODEL")
    embed_dim: int = Field(default=768, alias="EMBED_DIM")

    # Postgres
    postgres_user: str = Field(..., alias="POSTGRES_USER")
    postgres_password: SecretStr = Field(..., alias="POSTGRES_PASSWORD")
    postgres_db: str = Field(..., alias="POSTGRES_DB")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    database_url: SecretStr = Field(..., alias="DATABASE_URL")

    # Redis
    redis_url: str = Field(..., alias="REDIS_URL")

    # App
    app_env: str = Field(default="dev", alias="APP_ENV")
    log_LEVEL: str = Field(default="INFO", alias="LOG_LEVEL")
    api_port: int = Field(default=8000, alias="API_PORT")
    cors_origins: str = Field(default="http://localhost:5173", alias="CORS_ORIGINS")
    admin_api_key: SecretStr = Field(..., alias="ADMIN_API_KEY")
    data_encryption_key: SecretStr | None = Field(default=None, alias="DATA_ENCRYPTION_KEY")
    session_ttl_seconds: int = Field(default=28800, alias="SESSION_TTL_SECONDS")
    demo_mode: bool = Field(default=False, alias="DEMO_MODE")
    cookie_samesite: str = Field(default="", alias="COOKIE_SAMESITE")

    @field_validator("llm_provider")
    @classmethod
    def check_provider(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned != "gemini":
            raise ValueError("LLM_PROVIDER must be 'gemini'")
        return cleaned

    @field_validator(
        "judge_model",
        "judge_fallback_model",
        "embed_model",
        "postgres_user",
        "postgres_db",
        "redis_url",
    )
    @classmethod
    def check_non_empty_str(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be empty")
        return cleaned

    @field_validator("gemini_api_key", "postgres_password", "database_url", "admin_api_key")
    @classmethod
    def check_non_empty_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("embed_dim")
    @classmethod
    def check_embed_dim(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("EMBED_DIM must be positive")
        return value

    @property
    def log_level(self) -> str:
        return self.log_LEVEL

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def encryption_master_secret(self) -> str:
        """Dedicated DATA_ENCRYPTION_KEY when set; falls back to ADMIN_API_KEY in local dev."""
        if self.data_encryption_key and self.data_encryption_key.get_secret_value().strip():
            return self.data_encryption_key.get_secret_value().strip()
        return self.admin_api_key.get_secret_value().strip()

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() in ("prod", "production")

    @property
    def effective_cookie_samesite(self) -> str:
        raw = self.cookie_samesite.strip().lower()
        if raw in ("lax", "strict", "none"):
            return raw
        return "none" if self.is_production else "lax"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_app_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or (PROJECT_ROOT / "config.yaml")
    with cfg_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)
