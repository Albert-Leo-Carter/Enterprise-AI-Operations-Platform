"""Configuration for EAOP SupplyChainX Backend (`eaop-supplychainx-api`, port 8101)."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
import sys

from pydantic_settings import BaseSettings, SettingsConfigDict


def attach_monorepo_packages() -> None:
    """Attach `shared/iam_sdk`, `shared/platform_core`, and backend root to sys.path."""
    # File is at apps/supplychainx/backend/app/core/config.py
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

    APP_NAME: str = "eaop-supplychainx-api"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    PORT: int = 8101

    # Independent logical database `eaop_supplychainx` (NOBYPASSRLS roles eaop_scx_owner / eaop_scx_app)
    DATABASE_URL: str = "postgresql+asyncpg://eaop_scx_app:change_me@127.0.0.1:5433/eaop_supplychainx"
    SYNC_DATABASE_URL: str = "postgresql+psycopg://eaop_scx_owner:change_me@127.0.0.1:5433/eaop_supplychainx"
    MIGRATION_DATABASE_URL: str = ""

    # Redis 7 coordinator (dedicated prefix `eaop:scx:`, Fail-Closed by default)
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:scx:"
    COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR: bool = True
    DEFAULT_LEASE_TTL_SECONDS: int = 30

    # IAM RS256 JWKS verification
    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "https://iam.eaop.internal"
    IAM_APP_CODE: str = "eaop_supplychainx"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    # Upstream EAOP shared platform integrations (Group Approval Center + M3 Model Gateway)
    APPROVAL_CENTER_BASE_URL: str = ""
    APPROVAL_ALLOWED_HOSTS: str = "127.0.0.1,eaop-workflow-api"
    APPROVAL_TIMEOUT_SECONDS: float = 5.0

    MODEL_GATEWAY_BASE_URL: str = ""
    MODEL_GATEWAY_ALLOWED_HOSTS: str = "127.0.0.1,eaop-ai-api"
    MODEL_GATEWAY_DEFAULT_MODEL: str = "gpt-4o-mini"
    MODEL_GATEWAY_TIMEOUT_SECONDS: float = 8.0
    OUTBOUND_SSRF_RESOLVE_DNS: bool = True

    # Procurement & inventory governance thresholds
    PO_APPROVAL_THRESHOLD_CNY: Decimal = Decimal("50000.000000")
    PO_APPROVAL_THRESHOLD_USD: Decimal = Decimal("10000.000000")
    PO_APPROVAL_THRESHOLD_EUR: Decimal = Decimal("10000.000000")
    PO_APPROVAL_THRESHOLD_DEFAULT: Decimal = Decimal("50000.000000")
    THREE_WAY_MATCH_AMOUNT_TOLERANCE: Decimal = Decimal("0.010000")
    SLOW_MOVING_DAYS_THRESHOLD: int = 90

    # Health & request guard
    HEALTH_REQUIRE_REDIS: bool | None = None
    HEALTH_CHECK_TIMEOUT_SECONDS: float = 2.0
    MAX_REQUEST_BODY_BYTES: int = 2_097_152  # 2 MiB

    def approval_threshold_for_currency(self, currency: str) -> Decimal:
        ccy = (currency or "").strip().upper()
        mapping = {
            "CNY": self.PO_APPROVAL_THRESHOLD_CNY,
            "USD": self.PO_APPROVAL_THRESHOLD_USD,
            "EUR": self.PO_APPROVAL_THRESHOLD_EUR,
        }
        return mapping.get(ccy, self.PO_APPROVAL_THRESHOLD_DEFAULT)

    def parsed_approval_allowed_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in (self.APPROVAL_ALLOWED_HOSTS or "").split(",") if h.strip())

    def parsed_model_gateway_allowed_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in (self.MODEL_GATEWAY_ALLOWED_HOSTS or "").split(",") if h.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
