"""Configuration for EAOP Workflow Engine & Multi-Level Approval Center (`eaop-workflow-approval-api`, port 8094)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import sys

from pydantic_settings import BaseSettings, SettingsConfigDict


def attach_monorepo_packages() -> None:
    """Attach `shared/iam_sdk`, `shared/platform_core`, and `platform/approval` to sys.path."""
    # File is at platform/workflow/app/core/config.py -> repo root is 4 parents up
    here = Path(__file__).resolve()
    repo_root = here.parents[4] if len(here.parents) >= 5 else here.parents[-1]
    candidates = [
        repo_root / "shared" / "iam_sdk",
        repo_root / "shared" / "platform_core",
        repo_root / "platform" / "approval",
        Path("/shared/iam_sdk"),
        Path("/shared/platform_core"),
        Path("/platform/approval"),
    ]
    for path in candidates:
        p_str = str(path)
        if path.exists() and p_str not in sys.path:
            sys.path.insert(0, p_str)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "eaop-workflow-approval-api"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    PORT: int = 8094

    # Independent logical database `eaop_workflow` (NOBYPASSRLS roles eaop_wf_owner / eaop_wf_app)
    DATABASE_URL: str = "postgresql+asyncpg://eaop_wf_app:change_me@127.0.0.1:5433/eaop_workflow"
    SYNC_DATABASE_URL: str = "postgresql+psycopg://eaop_wf_owner:change_me@127.0.0.1:5433/eaop_workflow"
    MIGRATION_DATABASE_URL: str = ""

    # Redis 7 coordinator (dedicated prefix `eaop:wf:`, Fail-Closed by default)
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:wf:"
    COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR: bool = True
    DEFAULT_LEASE_TTL_SECONDS: int = 60
    DEFAULT_MAX_CONCURRENT_RUNS_PER_TENANT: int = 50
    DEFAULT_MAX_CONCURRENT_RUNS_PER_WORKFLOW: int = 20

    # IAM RS256 JWKS verification
    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "https://iam.eaop.internal"
    IAM_APP_CODE: str = "eaop_workflow"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    # Webhook callback security (SSRF + HMAC-SHA256)
    WEBHOOK_SIGNING_SECRET: str = "eaop-wf-webhook-dev-secret-change-in-prod"
    WEBHOOK_ALLOWED_HOSTS: str = ""
    WEBHOOK_TIMEOUT_SECONDS: float = 5.0
    WEBHOOK_SSRF_RESOLVE_DNS: bool = True

    # Health & request guard
    HEALTH_REQUIRE_REDIS: bool | None = None
    HEALTH_CHECK_TIMEOUT_SECONDS: float = 2.0
    MAX_REQUEST_BODY_BYTES: int = 1_048_576  # 1 MiB

    def parsed_webhook_allowed_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in (self.WEBHOOK_ALLOWED_HOSTS or "").split(",") if h.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
