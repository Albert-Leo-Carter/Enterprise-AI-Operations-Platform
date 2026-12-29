"""Runtime configuration with fail-closed production security validation."""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "EAOP-IAM"
    DEBUG: bool = True

    IAM_ISSUER: str = "https://iam.eaop.internal"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    RSA_KEY_BITS: int = 2048

    # MultiFernet comma-separated 32-byte base64 keys for encrypting RSA private PEMs at rest
    KEY_ENCRYPTION_KEY: str = ""
    # Comma-separated "app_code:secret" pairs for internal service-to-service AuthZ endpoints
    INTERNAL_SERVICE_KEYS: str = ""

    # CORS origins (comma-separated)
    CORS_ALLOW_ORIGINS: str = "http://localhost:5173,http://localhost:8080,http://127.0.0.1:5173"

    # Database (SQLite allowed strictly for development/testing)
    DATABASE_URL: str = "sqlite+aiosqlite:///./eaop_iam_dev.db"
    SYNC_DATABASE_URL: str = "sqlite:///./eaop_iam_dev.db"

    # Redis 7 (Revocation, Token Version, AuthZ Snapshot Cache, Login Rate Limiting)
    REDIS_URL: str = "redis://localhost:6380/0"
    # Fail closed (HTTP 503) on Redis outage during token revocation checks.
    # None -> automatically True outside development/testing when REDIS_URL is configured.
    REDIS_FAIL_CLOSED: bool | None = None

    # Default security policy parameters
    LOGIN_MAX_ATTEMPTS: int = 5
    LOGIN_WINDOW_SECONDS: int = 300
    ACCOUNT_LOCK_MINUTES: int = 15
    AUTHZ_CACHE_TTL_SECONDS: int = 60

    # Metrics
    METRICS_ENABLED: bool = True
    METRICS_AUTH_TOKEN: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOW_ORIGINS.split(",") if o.strip()]

    @property
    def internal_service_keys_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for item in self.INTERNAL_SERVICE_KEYS.split(","):
            raw = item.strip()
            if not raw or ":" not in raw:
                continue
            app_code, secret = raw.split(":", 1)
            app_code = app_code.strip().lower()
            secret = secret.strip()
            if app_code and secret:
                mapping[app_code] = secret
        return mapping


def parse_fernet_keys_csv(raw_keys: str) -> list[bytes]:
    """Validate and return comma-separated Fernet keys (first encrypts, all decrypt)."""
    parts = [p.strip() for p in (raw_keys or "").split(",") if p.strip()]
    if not parts:
        raise ValueError("KEY_ENCRYPTION_KEY is empty")
    keys: list[bytes] = []
    for part in parts:
        kb = part.encode("utf-8")
        Fernet(kb)
        keys.append(kb)
    return keys


def validate_runtime_security(settings: Settings) -> None:
    """Fail closed when running outside development with insecure configuration."""
    env = settings.APP_ENV.lower()
    if env == "development":
        return

    violations: list[str] = []
    if settings.DEBUG:
        violations.append("DEBUG must be False outside development")
    if not settings.DATABASE_URL.startswith("postgresql") or not settings.SYNC_DATABASE_URL.startswith("postgresql"):
        violations.append("DATABASE_URL and SYNC_DATABASE_URL must use PostgreSQL outside development")
    if settings.ACCESS_TOKEN_EXPIRE_MINUTES < 1 or settings.ACCESS_TOKEN_EXPIRE_MINUTES > 60:
        violations.append("ACCESS_TOKEN_EXPIRE_MINUTES must be between 1 and 60 outside development")

    if env != "testing":
        if not settings.KEY_ENCRYPTION_KEY or not settings.KEY_ENCRYPTION_KEY.strip():
            violations.append("KEY_ENCRYPTION_KEY must be configured outside development/testing")
        else:
            try:
                parse_fernet_keys_csv(settings.KEY_ENCRYPTION_KEY)
            except Exception:
                violations.append("KEY_ENCRYPTION_KEY must contain valid Fernet base64 key(s)")

        if not settings.INTERNAL_SERVICE_KEYS.strip():
            violations.append("INTERNAL_SERVICE_KEYS must be configured outside development/testing")
        else:
            for app_code, sec in settings.internal_service_keys_map.items():
                if len(sec) < 24 or sec.startswith("<REPLACE_"):
                    violations.append(f"INTERNAL_SERVICE_KEYS secret for '{app_code}' is weak or placeholder")

        if not settings.REDIS_URL.startswith(("redis://", "rediss://")):
            violations.append("REDIS_URL must be configured outside development/testing")

    if violations:
        raise RuntimeError("Insecure EAOP-IAM runtime configuration: " + "; ".join(violations))


@lru_cache
def get_settings() -> Settings:
    return Settings()
