"""Configuration for EAOP Unified Agent Engine (M4)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    APP_NAME: str = "EAOP-Agent-Engine"
    DEBUG: bool = False
    HOST: str = "127.0.0.1"
    PORT: int = 8096

    # Shared `eaop_ai` logical DB accessed by NOBYPASSRLS role `eaop_ai_app`
    DATABASE_URL: str = "sqlite+aiosqlite:///./eaop_agent_dev.db"
    SYNC_DATABASE_URL: str = "sqlite:///./eaop_agent_dev.db"
    MIGRATION_DATABASE_URL: str = ""

    # Redis coordination (dedicated prefix `eaop:ai:agent:`, bounded TTLs, NEVER FLUSHDB/FLUSHALL)
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:ai:agent:"
    COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR: bool = True

    # M3 Unified Model Gateway (ZERO duplicate provider adapters in Agent Engine!)
    MODEL_GATEWAY_URL: str = "http://127.0.0.1:8095"
    MODEL_GATEWAY_TIMEOUT_SECONDS: float = 45.0
    ALLOW_MOCK_GATEWAY_FALLBACK: bool = False

    # EAOP IAM Integration (`shared/iam_sdk`)
    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "https://iam.eaop.internal"
    IAM_APP_CODE: str = "eaop_iam"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    # Runtime safety, budgets, concurrency, leases & SSRF
    DEFAULT_MAX_STEPS: int = 12
    DEFAULT_RUN_TIMEOUT_SECONDS: int = 120
    DEFAULT_LEASE_TTL_SECONDS: int = 60
    DEFAULT_MAX_CONCURRENT_RUNS_PER_TENANT: int = 20
    DEFAULT_MAX_CONCURRENT_RUNS_PER_AGENT: int = 10
    MAX_CONTEXT_MESSAGES: int = 24
    MAX_PROMPT_CHARS: int = 32000
    ALLOWED_INTERNAL_TOOL_HOSTS: str = ""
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
    def allowed_internal_tool_hosts(self) -> frozenset[str]:
        return frozenset(h.strip().lower() for h in self.ALLOWED_INTERNAL_TOOL_HOSTS.split(",") if h.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
