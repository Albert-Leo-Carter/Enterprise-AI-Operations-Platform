from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

VALID_AUTH_MODES: frozenset[str] = frozenset({"local", "hybrid", "iam"})


def validate_auth_mode(raw_mode: str) -> str:
    """Strictly validate AUTH_MODE against the allowlist (fail-closed, RX-01)."""
    normalized = (raw_mode or "").strip().lower()
    if normalized not in VALID_AUTH_MODES:
        raise ValueError(
            f"Invalid AUTH_MODE {raw_mode!r}; must be one of {sorted(VALID_AUTH_MODES)}"
        )
    return normalized


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "ReconcileX"
    DEBUG: bool = True
    SECRET_KEY: str = "dev-secret-key-please-override-in-production-64-chars-minimum"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    JWT_ALGORITHM: str = "HS256"
    ALLOW_DEV_TENANT_BOOTSTRAP: bool = True
    ALLOW_SELF_SERVICE_TENANT_REGISTRATION: bool = False
    MAX_UPLOAD_BYTES: int = 100 * 1024 * 1024
    MAX_IMPORT_ROWS: int = 500_000

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./reconcilex_dev.db"
    SYNC_DATABASE_URL: str = "sqlite:///./reconcilex_dev.db"

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    CELERY_TASK_ALWAYS_EAGER: bool = True

    # Storage & DuckDB
    STORAGE_ROOT: str = "./storage"
    DUCKDB_TMP_DIR: str = "./duckdb_tmp"
    DUCKDB_MEMORY_LIMIT: str = "2GB"
    DUCKDB_THREADS: int = 4

    # Confirmed approval policy defaults (CNY): <= 10,000 L1; 10,000.01~50,000 L1+voucher; > 50,000 L1+L2 dual
    DEFAULT_LOW_RISK_THRESHOLD: Decimal = Decimal("10000.0000")
    DEFAULT_HIGH_RISK_THRESHOLD: Decimal = Decimal("50000.0000")

    # AI Gateway (supports mock, openai_compatible, and EAOP group M3 eaop_gateway)
    LLM_PROVIDER: str = "mock"
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "mock-reconcilex-v1"
    MODEL_GATEWAY_URL: str = ""
    MODEL_GATEWAY_ALLOWED_HOSTS: str = "127.0.0.1,eaop-modelgate-proxy,eaop-ai-api,eaop-model-gateway,eaop-ai-gateway"
    MODEL_GATEWAY_DEFAULT_MODEL: str = "gpt-4o-mini"
    MODEL_GATEWAY_TIMEOUT_SECONDS: float = 30.0
    OUTBOUND_SSRF_RESOLVE_DNS: bool = True

    # V1.2 Automated Connectors: MultiFernet credential encryption & SSRF boundary
    CREDENTIALS_ENCRYPTION_KEY: str = ""
    ALLOW_PRIVATE_CONNECTOR_ENDPOINTS: bool = False
    ALLOWED_CONNECTOR_HOSTS: str = ""

    # CORS & Trusted Reverse Proxy Configuration (RX-03 / RX-07)
    CORS_ALLOW_ORIGINS: str = "http://localhost:5173,http://localhost:8080,http://127.0.0.1:5173"
    TRUSTED_PROXY_IPS: str = "172.16.0.0/12,10.0.0.0/8,127.0.0.1"

    # V1.2.1 Cold Parquet Archival & Prometheus Observability
    COLD_ARCHIVE_ENABLED: bool = True
    COLD_ARCHIVE_ROOT: str = "./cold_archive"
    COLD_ARCHIVE_RETENTION_DAYS: int = 90
    COLD_ARCHIVE_ZSTD_LEVEL: int = 6
    COLD_ARCHIVE_PRUNE_HOT_FILES: bool = False

    METRICS_ENABLED: bool = True
    METRICS_AUTH_TOKEN: str = ""
    PROMETHEUS_MULTIPROC_DIR: str = ""

    # EAOP Phase 2 Unified IAM Integration (defaults strictly to 'local' for 100% backward compatibility)
    # local: existing local HS256 auth | hybrid: accept both HS256 & EAOP IAM RS256 | iam: require EAOP IAM RS256
    AUTH_MODE: str = "local"
    EAOP_IAM_BASE_URL: str = ""
    EAOP_IAM_ISSUER: str = "https://iam.eaop.internal"
    EAOP_IAM_APP_CODE: str = "reconcilex"
    EAOP_IAM_INTERNAL_SERVICE_KEY: str = ""
    EAOP_IAM_REDIS_URL: str = ""
    IAM_FAIL_CLOSED_ON_REDIS_ERROR: bool = True

    @field_validator("AUTH_MODE")
    @classmethod
    def _validate_auth_mode_field(cls, value: str) -> str:
        return validate_auth_mode(value)

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ALLOW_ORIGINS.split(",") if origin.strip()]

    @property
    def allowed_connector_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in self.ALLOWED_CONNECTOR_HOSTS.split(",") if h.strip())

    @property
    def model_gateway_allowed_hosts(self) -> tuple[str, ...]:
        return tuple(h.strip().lower() for h in (self.MODEL_GATEWAY_ALLOWED_HOSTS or "").split(",") if h.strip())

    @property
    def storage_path(self) -> Path:
        path = Path(self.STORAGE_ROOT).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def cold_archive_path(self) -> Path:
        path = Path(self.COLD_ARCHIVE_ROOT).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path


INSECURE_DEFAULT_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "dev-secret-key-please-override-in-production-64-chars-minimum",
        "change-me-to-a-strong-random-64-char-secret-in-production",
        "secret",
        "changeme",
    }
)


def validate_runtime_security(settings: Settings) -> None:
    """Fail closed when running with invalid AUTH_MODE or insecure non-dev defaults."""
    try:
        validate_auth_mode(settings.AUTH_MODE)
    except ValueError as exc:
        raise RuntimeError(f"Insecure runtime configuration: {exc}") from exc

    if settings.APP_ENV.lower() == "development":
        return

    violations: list[str] = []
    if len(settings.SECRET_KEY) < 32 or settings.SECRET_KEY in INSECURE_DEFAULT_SECRET_KEYS:
        violations.append("SECRET_KEY must be >= 32 chars and not a known default")
    if not settings.DATABASE_URL.startswith("postgresql") or not settings.SYNC_DATABASE_URL.startswith("postgresql"):
        violations.append("DATABASE_URL and SYNC_DATABASE_URL must use PostgreSQL outside development")
    if settings.DEBUG:
        violations.append("DEBUG must be False outside development")
    if settings.CELERY_TASK_ALWAYS_EAGER:
        violations.append("CELERY_TASK_ALWAYS_EAGER must be False outside development")
    if settings.ALLOW_DEV_TENANT_BOOTSTRAP:
        violations.append("ALLOW_DEV_TENANT_BOOTSTRAP must be False outside development")
    if "*" in settings.cors_origins_list:
        violations.append("CORS_ALLOW_ORIGINS must not contain '*' outside development")
    if settings.AUTH_MODE in ("hybrid", "iam") and not settings.EAOP_IAM_BASE_URL.strip():
        violations.append("EAOP_IAM_BASE_URL must be configured when AUTH_MODE is hybrid/iam outside development")
    if settings.APP_ENV.lower() != "testing":
        if not settings.CREDENTIALS_ENCRYPTION_KEY or not settings.CREDENTIALS_ENCRYPTION_KEY.strip():
            violations.append("CREDENTIALS_ENCRYPTION_KEY must be configured outside development")
        else:
            try:
                from app.core.crypto import validate_fernet_keys_csv

                validate_fernet_keys_csv(settings.CREDENTIALS_ENCRYPTION_KEY)
            except Exception:
                violations.append("CREDENTIALS_ENCRYPTION_KEY must contain valid Fernet base64 key(s)")

    if violations:
        raise RuntimeError("Insecure runtime configuration: " + "; ".join(violations))


@lru_cache
def get_settings() -> Settings:
    return Settings()
