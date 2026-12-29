"""Configuration for EAOP M6 Knowledge Base, RAG Engine, 5-Layer Memory & Tool Registry."""

from __future__ import annotations

from functools import lru_cache
import sys
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def attach_monorepo_packages() -> None:
    """Ensure shared/platform_core, shared/iam_sdk, and M6 domain packages are importable."""
    cur_parents = Path(__file__).resolve().parents
    roots: list[Path] = [Path("/")]
    for idx in range(min(len(cur_parents), 6)):
        roots.append(cur_parents[idx])

    rel_candidates = (
        Path("shared/platform_core"),
        Path("shared/iam_sdk"),
        Path("ai/knowledge-base"),
        Path("ai/memory"),
        Path("ai/tool-registry"),
    )
    for root in roots:
        for rel in rel_candidates:
            cand = root / rel
            if cand.is_dir() and str(cand) not in sys.path:
                sys.path.insert(0, str(cand))


attach_monorepo_packages()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "eaop-rag-memory-api"
    APP_ENV: str = "production"
    DEBUG: bool = False
    HOST: str = "0.0.0.0"
    PORT: int = 8098

    # Database (eaop_ai shared logical database, NOBYPASSRLS roles)
    DATABASE_URL: str = "sqlite+aiosqlite:///./eaop_rag_memory.db"
    SYNC_DATABASE_URL: str = "sqlite:///./eaop_rag_memory.db"
    MIGRATION_DATABASE_URL: str = ""

    # Redis 7 (DB 1, mandatory eaop:ai:m6: prefix, Fail-Closed by default)
    REDIS_URL: str = ""
    REDIS_KEY_PREFIX: str = "eaop:ai:m6:"
    REDIS_FAIL_CLOSED: bool = True
    ALLOW_IN_MEMORY_REDIS_FOR_TESTS: bool = False
    HEALTH_REQUIRE_REDIS: bool | None = None
    HEALTH_CHECK_TIMEOUT_SECONDS: float = 2.0

    # IAM Zero-Trust
    IAM_BASE_URL: str = "http://127.0.0.1:8090"
    IAM_ISSUER: str = "eaop-iam"
    IAM_APP_CODE: str = "eaop_ai"
    IAM_INTERNAL_SERVICE_KEY: str = ""
    IAM_REDIS_URL: str = ""

    # M3 Model Gateway (all embeddings & rerank route through M3)
    MODEL_GATEWAY_URL: str = "mock://model-gateway"
    DEFAULT_EMBEDDING_MODEL: str = "text-embedding-3-small"
    DEFAULT_RERANK_MODEL: str = "bge-reranker-v2-m3"
    MODEL_GATEWAY_TIMEOUT_SECONDS: float = 15.0

    # RAG & Vector defaults
    RAG_VECTOR_BACKEND: str = "pg_hybrid"
    RAG_RRF_K: int = 60
    RAG_DEFAULT_TOP_K: int = 5
    RAG_MAX_TOP_K: int = 20

    # Tool Registry SSRF & Execution
    SSRF_ALLOWED_HOSTS: str = ""
    SSRF_RESOLVE_DNS: bool = True
    TOOL_DEFAULT_TIMEOUT_SECONDS: float = 10.0

    # CORS & Metrics
    CORS_ORIGINS: str = "http://localhost:8092,http://127.0.0.1:8092"
    METRICS_ENABLED: bool = True
    MAX_REQUEST_BODY_BYTES: int = 10 * 1024 * 1024

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def ssrf_allowed_hosts_list(self) -> list[str]:
        return [h.strip() for h in self.SSRF_ALLOWED_HOSTS.split(",") if h.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
