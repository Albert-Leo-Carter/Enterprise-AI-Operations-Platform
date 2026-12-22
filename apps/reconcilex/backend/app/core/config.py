from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # AI Gateway (develop first, plug in real LLM later)
    LLM_PROVIDER: str = "mock"
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "mock-reconcilex-v1"

    # V1.2 Automated Connectors: MultiFernet credential encryption & SSRF boundary
    CREDENTIALS_ENCRYPTION_KEY: str = ""
    ALLOW_PRIVATE_CONNECTOR_ENDPOINTS: bool = False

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
    """Fail closed when running outside development with insecure defaults."""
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
