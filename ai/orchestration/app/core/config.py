"""Configuration for EAOP Multi-Agent Orchestration Service (Phase 3 M5)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    APP_NAME: str = "EAOP-Multi-Agent-Orchestration"
    DEBUG: bool = False
    HOST: str = "127.0.0.1"
    PORT: int = 8097

    # Shared `eaop_ai` logical DB accessed by NOBYPASSRLS role `eaop_ai_app`
    DATABASE_URL: str = "sqlite+aiosqlite:///./eaop_orch_dev.db"
    SYNC_DATABASE_URL: str = "sqlite:///./eaop_orch_dev.db"
    MIGRATION_DATABASE_URL: str = ""

    # Redis coordination (dedicated prefix `eaop:ai:orch:`, bounded TTLs, NEVER FLUSHDB/FLUSHALL)
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:ai:orch:"
    COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR: bool = True

    # Layer-2 Upstreams: M3 Model Gateway (planner/supervisor) & M4 Agent Engine (sub-agents)
    MODEL_GATEWAY_URL: str = "http://127.0.0.1:8095"
    MODEL_GATEWAY_TIMEOUT_SECONDS: float = 45.0
    AGENT_ENGINE_URL: str = "http://127.0.0.1:8096"
    AGENT_ENGINE_TIMEOUT_SECONDS: float = 60.0
    ALLOW_MOCK_UPSTREAM_FALLBACK: bool = False

    # EAOP IAM Integration (`shared/iam_sdk`)
    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "https://iam.eaop.internal"
    IAM_APP_CODE: str = "eaop_iam"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    # Runtime safety, budgets, concurrency, leases & SSRF allowlist
    DEFAULT_MAX_HANDOFFS: int = 8
    DEFAULT_MAX_REPLANS: int = 2
    DEFAULT_MAX_WALL_SECONDS: int = 300
    DEFAULT_LEASE_TTL_SECONDS: int = 60
    DEFAULT_MAX_CONCURRENT_RUNS_PER_TENANT: int = 15
    DEFAULT_MAX_CONCURRENT_RUNS_PER_WORKFLOW: int = 8
    MAX_A2A_PAYLOAD_BYTES: int = 65536
    MAX_REQUEST_BODY_BYTES: int = 512 * 1024
    ALLOWED_UPSTREAM_HOSTS: str = "127.0.0.1,localhost,eaop-ai-api,eaop-agent-api,eaop-iam-api"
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
    def allowed_upstream_hosts(self) -> frozenset[str]:
        return frozenset(h.strip().lower() for h in self.ALLOWED_UPSTREAM_HOSTS.split(",") if h.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
