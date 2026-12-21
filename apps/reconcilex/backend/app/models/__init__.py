"""Export all ORM models and declare tenant-scoped tables requiring PostgreSQL RLS."""

from app.models.archive import ColdArchiveRecord
from app.models.batch_ops import (
    AiClusterRun,
    BatchApprovalRecord,
    BatchResolution,
    BatchResolutionItem,
    ExceptionCluster,
    ExceptionClusterMember,
)
from app.models.carryover import CrossPeriodCarryover
from app.models.connector import ConnectorCheckpoint, ConnectorRun, DataConnector
from app.models.exception import (
    AiAnalysisRun,
    ApprovalRecord,
    ExceptionResolution,
    ReconciliationException,
)
from app.models.governance import AuditLog, ReverificationRun, TaskCheckpoint
from app.models.ingestion import (
    DataSource,
    FieldMappingTemplate,
    ImportBatch,
    ImportRowError,
    StandardizedTransaction,
)
from app.models.reconciliation import (
    ReconciliationJob,
    ReconciliationMatch,
    ReconciliationMatchItem,
    ReconciliationRule,
)
from app.models.tenant import Role, Tenant, User, UserRole

# All tables that MUST have PostgreSQL Row-Level Security (RLS) enforced
TENANT_SCOPED_TABLES: tuple[str, ...] = (
    "users",
    "user_roles",
    "data_sources",
    "field_mapping_templates",
    "import_batches",
    "import_row_errors",
    "standardized_transactions",
    "reconciliation_rules",
    "reconciliation_jobs",
    "reconciliation_matches",
    "reconciliation_match_items",
    "reconciliation_exceptions",
    "ai_analysis_runs",
    "exception_resolutions",
    "approval_records",
    "reverification_runs",
    "audit_logs",
    "task_checkpoints",
    "exception_clusters",
    "exception_cluster_members",
    "ai_cluster_runs",
    "batch_resolutions",
    "batch_resolution_items",
    "batch_approval_records",
    "cross_period_carryovers",
    "data_connectors",
    "connector_runs",
    "connector_checkpoints",
    "cold_archive_records",
)

__all__ = [
    "Tenant",
    "User",
    "Role",
    "UserRole",
    "DataSource",
    "FieldMappingTemplate",
    "ImportBatch",
    "ImportRowError",
    "StandardizedTransaction",
    "ReconciliationRule",
    "ReconciliationJob",
    "ReconciliationMatch",
    "ReconciliationMatchItem",
    "ReconciliationException",
    "AiAnalysisRun",
    "ExceptionResolution",
    "ApprovalRecord",
    "ReverificationRun",
    "AuditLog",
    "TaskCheckpoint",
    "ExceptionCluster",
    "ExceptionClusterMember",
    "AiClusterRun",
    "BatchResolution",
    "BatchResolutionItem",
    "BatchApprovalRecord",
    "CrossPeriodCarryover",
    "DataConnector",
    "ConnectorRun",
    "ConnectorCheckpoint",
    "ColdArchiveRecord",
    "TENANT_SCOPED_TABLES",
]
