"""Configuration for EAOP Enterprise Unified Data Platform (`eaop-data-platform-api`, port 8093)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import sys

from pydantic_settings import BaseSettings, SettingsConfigDict


def attach_monorepo_packages() -> None:
    """Attach `shared/iam_sdk`, `shared/platform_core`, and `data/` root to sys.path."""
    # File is at data/app/core/config.py -> data_root is parents[2], repo_root is parents[3]
    here = Path(__file__).resolve()
    data_root = here.parents[2] if len(here.parents) >= 3 else here.parents[-1]
    repo_root = here.parents[3] if len(here.parents) >= 4 else data_root
    candidates = [
        data_root,
        repo_root / "shared" / "iam_sdk",
        repo_root / "shared" / "platform_core",
        Path("/app"),
        Path("/shared/iam_sdk"),
        Path("/shared/platform_core"),
    ]
    for path in candidates:
        p_str = str(path)
        if path.exists() and p_str not in sys.path:
            sys.path.insert(0, p_str)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "eaop-data-platform-api"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    PORT: int = 8093

    # Independent logical database `eaop_data` (NOBYPASSRLS roles eaop_data_owner / eaop_data_app)
    DATABASE_URL: str = "postgresql+asyncpg://eaop_data_app:change_me@127.0.0.1:5433/eaop_data"
    SYNC_DATABASE_URL: str = "postgresql+psycopg://eaop_data_owner:change_me@127.0.0.1:5433/eaop_data"
    MIGRATION_DATABASE_URL: str = ""

    # Redis 7 coordinator (dedicated prefix `eaop:data:`, Fail-Closed by default)
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:data:"
    COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR: bool = True
    DEFAULT_LEASE_TTL_SECONDS: int = 60

    # IAM RS256 JWKS verification
    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "https://iam.eaop.internal"
    IAM_APP_CODE: str = "eaop_data"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    # Connector security (SSRF + MultiFernet credentials encryption)
    CREDENTIALS_ENCRYPTION_KEYS: str = ""
    CONNECTOR_ALLOWED_HOSTS: str = ""
    CONNECTOR_SSRF_RESOLVE_DNS: bool = True
    CONNECTOR_HTTP_TIMEOUT_SECONDS: float = 10.0

    # Analytics repository backend (`duckdb` default; `clickhouse` reserved)
    ANALYTICS_BACKEND: str = "duckdb"
    CLICKHOUSE_URL: str = ""

    # Health & request guard
    HEALTH_REQUIRE_REDIS: bool | None = None
    HEALTH_CHECK_TIMEOUT_SECONDS: float = 2.0
    MAX_REQUEST_BODY_BYTES: int = 2_097_152  # 2 MiB

    def parsed_connector_allowed_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in (self.CONNECTOR_ALLOWED_HOSTS or "").split(",") if h.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
