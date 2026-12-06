"""Application settings (pydantic-settings)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_FALLBACK_SECRET = "dev-insecure-secret-do-not-use-in-prod"


class Settings(BaseSettings):
    """Runtime configuration, read from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    port: int = 8080
    app_env: Literal["dev", "test", "staging", "prod"] = "dev"
    database_url: str = "sqlite:///./docforge.db"

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    access_token_ttl_hours: int = 12

    storage_root: str = "./var/storage"
    max_upload_bytes: int = 26_214_400
    allowed_extensions: str = "pdf,pptx,xlsx,csv,json,txt"

    ninerouter_base_url: str = "http://127.0.0.1:20128"
    ninerouter_api_key: str = ""
    ninerouter_default_model: str = "default"
    ninerouter_mock: bool = False
    ninerouter_connect_timeout: float = 5.0
    ninerouter_read_timeout: float = 120.0
    ninerouter_max_retries: int = 2
    ninerouter_mock_fixtures_dir: str = "tests/fixtures/ai"

    cors_allowed_origins: str = "http://localhost:3000,http://localhost:3001"

    ai_max_repair_attempts: int = Field(default=2, ge=0, le=5)

    @model_validator(mode="after")
    def _validate_secret(self) -> Settings:
        if not self.jwt_secret and self.app_env not in ("dev", "test"):
            raise ValueError("JWT_SECRET wajib diisi saat APP_ENV != dev/test")
        if not self.jwt_secret:
            self.jwt_secret = DEV_FALLBACK_SECRET
        return self

    @property
    def allowed_extension_set(self) -> set[str]:
        return {
            e.strip().lower().lstrip(".") for e in self.allowed_extensions.split(",") if e.strip()
        }

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def is_mock_ai(self) -> bool:
        return bool(self.ninerouter_mock)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
