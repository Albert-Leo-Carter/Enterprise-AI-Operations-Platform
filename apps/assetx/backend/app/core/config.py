"""Configuration for EAOP AssetX Backend (`eaop-assetx-api`, port 8104)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import sys

from pydantic_settings import BaseSettings, SettingsConfigDict


def attach_monorepo_packages() -> None:
    """Attach `shared/iam_sdk`, `shared/platform_core`, and backend root to sys.path."""
    # File is at apps/assetx/backend/app/core/config.py
    # backend_root = parents[2], repo_root = parents[5]
    here = Path(__file__).resolve()
    backend_root = here.parents[2] if len(here.parents) >= 3 else here.parents[-1]
    repo_root = here.parents[5] if len(here.parents) >= 6 else backend_root
    candidates = [
        backend_root,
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

    APP_NAME: str = "eaop-assetx-api"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    PORT: int = 8104

    # Independent logical database `eaop_assetx` (NOBYPASSRLS roles eaop_assetx_owner / eaop_assetx_app)
    DATABASE_URL: str = "postgresql+asyncpg://eaop_assetx_app:change_me@127.0.0.1:5433/eaop_assetx"
    SYNC_DATABASE_URL: str = "postgresql+psycopg://eaop_assetx_owner:change_me@127.0.0.1:5433/eaop_assetx"
    MIGRATION_DATABASE_URL: str = ""

    # Redis 7 coordinator (dedicated prefix `eaop:assetx:`, Fail-Closed by default)
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:assetx:"
    COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR: bool = True
    DEFAULT_LEASE_TTL_SECONDS: int = 30

    # IAM RS256 JWKS verification
    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "https://iam.eaop.internal"
    IAM_APP_CODE: str = "eaop_assetx"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    # Upstream EAOP shared platform integrations (Group Approval Center + M3 Model Gateway)
    APPROVAL_CENTER_BASE_URL: str = ""
    APPROVAL_ALLOWED_HOSTS: str = "127.0.0.1,eaop-workflow-api"
    APPROVAL_TIMEOUT_SECONDS: float = 5.0
    HIGH_VALUE_APPROVAL_THRESHOLD: str = "50000.000000"

    MODEL_GATEWAY_BASE_URL: str = ""
    MODEL_GATEWAY_ALLOWED_HOSTS: str = "127.0.0.1,eaop-ai-api"
    MODEL_GATEWAY_DEFAULT_MODEL: str = "gpt-4o-mini"
    MODEL_GATEWAY_TIMEOUT_SECONDS: float = 8.0
    OUTBOUND_SSRF_RESOLVE_DNS: bool = True

    # Health & request guard
    HEALTH_REQUIRE_REDIS: bool | None = None
    HEALTH_CHECK_TIMEOUT_SECONDS: float = 2.0
    MAX_REQUEST_BODY_BYTES: int = 2_097_152  # 2 MiB

    def parsed_approval_allowed_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in (self.APPROVAL_ALLOWED_HOSTS or "").split(",") if h.strip())

    def parsed_model_gateway_allowed_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in (self.MODEL_GATEWAY_ALLOWED_HOSTS or "").split(",") if h.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
