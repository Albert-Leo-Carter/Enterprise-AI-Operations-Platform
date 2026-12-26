"""Configuration management for EAOP Unified Model Gateway."""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    APP_NAME: str = "EAOP-Model-Gateway"
    DEBUG: bool = False
    HOST: str = "127.0.0.1"
    PORT: int = 8095

    DATABASE_URL: str = "sqlite+aiosqlite:///./eaop_ai_dev.db"
    SYNC_DATABASE_URL: str = "sqlite:///./eaop_ai_dev.db"
    MIGRATION_DATABASE_URL: str = ""

    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:ai:gateway:"

    GATEWAY_ENCRYPTION_KEYS: str = ""
    GATEWAY_ENCRYPTION_KEY_ID: str = "mk-v1"

    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "https://iam.eaop.internal"
    IAM_APP_CODE: str = "eaop_iam"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    MAX_REQUEST_BODY_BYTES: int = 1048576  # 1 MiB default limit
    DEFAULT_REQUEST_TIMEOUT_SECONDS: float = 30.0
    DEFAULT_CONNECT_TIMEOUT_SECONDS: float = 5.0
    CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = 5
    CIRCUIT_BREAKER_OPEN_SECONDS: int = 60
    ALLOW_MOCK_PROVIDER: bool = True
    ALLOWED_INTERNAL_ENDPOINTS: str = ""
    METRICS_ENABLED: bool = True
    HEALTH_CHECK_TIMEOUT_SECONDS: float = 2.5
    HEALTH_REQUIRE_REDIS: bool | None = None
    CORS_ALLOW_ORIGINS: str = "http://127.0.0.1:8092,http://localhost:8092"

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() in {"prod", "production"}

    @property
    def cors_origins_list(self) -> list[str]:
        return [x.strip() for x in self.CORS_ALLOW_ORIGINS.split(",") if x.strip()]

    @property
    def allowed_internal_hosts(self) -> frozenset[str]:
        return frozenset(h.strip().lower() for h in self.ALLOWED_INTERNAL_ENDPOINTS.split(",") if h.strip())

    def resolve_encryption_keys(self) -> list[str]:
        raw = [k.strip() for k in self.GATEWAY_ENCRYPTION_KEYS.split(",") if k.strip() and not k.strip().startswith("REPLACE_")]
        if raw:
            return raw
        if self.is_production:
            raise RuntimeError("GATEWAY_ENCRYPTION_KEYS must be explicitly configured in production")
        # Deterministic dev/test ephemeral key generated per process if unset in non-production
        return [_DEV_EPHEMERAL_FERNET_KEY]


_DEV_EPHEMERAL_FERNET_KEY = Fernet.generate_key().decode("ascii")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
