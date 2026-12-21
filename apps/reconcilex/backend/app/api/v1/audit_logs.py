from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.tenant import TenantContext
from app.models.governance import AuditLog
from app.models.tenant import User
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.import_batch import AuditLogResponse

router = APIRouter(prefix="/audit-logs", tags=["Audit Logs"])

_SYSTEM_ACTOR_LABELS: dict[str, str] = {
    "system": "系统调度器",
    "celery-worker": "Celery 异步队列",
    "celery-worker-ingest": "Celery 账单标准化队列",
    "standardizer-eager": "账单标准化引擎",
    "duckdb-reconciler": "DuckDB 对账引擎",
    "batch-reverify-worker": "批量复核引擎",
    "carryover-engine": "跨期挂账引擎",
    "carryover-watchdog": "跨期超期巡检",
    "cold-archive-engine": "ZSTD 冷归档引擎",
    "cold-archive-worker": "ZSTD 冷归档任务",
    "cold-archive-beat": "ZSTD 定时归档任务",
    "langgraph-attribution-agent": "LangGraph 单笔归因代理",
    "langgraph-cluster-agent": "LangGraph 聚类归因代理",
    "SYSTEM_AI_AGENT": "LangGraph 只读代理",
    "cli:init_tenant": "管理员 CLI 初始化",
    "dev:bootstrap-endpoint": "开发环境初始化",
    "self-service:register": "租户自助注册",
}


def _try_parse_uuid(val: str | None) -> UUID | None:
    if not val:
        return None
    try:
        return UUID(val)
    except (ValueError, AttributeError):
        return None


@router.get("", response_model=ApiResponse[PaginatedData[AuditLogResponse]])
async def list_audit_logs_endpoint(
    request: Request,
    action: str | None = Query(default=None),
    actor_type: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("audit_log:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[AuditLogResponse]]:
    stmt = select(AuditLog).where(AuditLog.tenant_id == ctx.tenant_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if actor_type:
        stmt = stmt.where(AuditLog.actor_type == actor_type)
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    if search and search.strip():
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                AuditLog.action.ilike(pat),
                AuditLog.trace_id.ilike(pat),
                AuditLog.actor_id.ilike(pat),
                AuditLog.resource_type.ilike(pat),
            )
        )

    total = int((await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    rows = (
        await session.execute(
            stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()

    user_ids = {
        uid
        for r in rows
        if r.actor_type == "USER" and (uid := _try_parse_uuid(r.actor_id)) is not None
    }
    user_labels: dict[str, str] = {}
    if user_ids:
        urows = (
            await session.execute(
                select(User.id, User.full_name, User.email).where(
                    User.tenant_id == ctx.tenant_id,
                    User.id.in_(user_ids),
                )
            )
        ).all()
        user_labels = {str(uid): f"{full_name} ({email})" for uid, full_name, email in urows}

    serialized: list[AuditLogResponse] = []
    for r in rows:
        dto = AuditLogResponse.model_validate(r)
        display: str | None = None
        if r.actor_type == "USER":
            display = user_labels.get(r.actor_id)
        elif r.actor_id.startswith("webhook:"):
            display = "签名 Webhook 通道"
        elif r.actor_id.startswith("connector:"):
            display = "自动化连接器任务"
        elif r.actor_id.startswith("cold-archive"):
            display = "ZSTD 冷归档引擎"
        else:
            display = _SYSTEM_ACTOR_LABELS.get(r.actor_id)
        if display:
            dto = dto.model_copy(update={"actor_display_name": display})
        serialized.append(dto)

    return ApiResponse(
        data=PaginatedData(
            items=serialized,
            total=total,
            page=page,
            page_size=page_size,
        ),
        trace_id=request.state.trace_id,
    )
