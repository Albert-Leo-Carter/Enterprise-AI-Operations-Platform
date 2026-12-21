from fastapi import APIRouter

from app.api.v1 import (
    analytics,
    approvals,
    archives,
    audit_logs,
    auth,
    carryovers,
    connectors,
    data_sources,
    exceptions,
    imports,
    mappings,
    reconciliation,
    tenants,
    webhooks,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(tenants.router)
api_router.include_router(data_sources.router)
api_router.include_router(mappings.router)
api_router.include_router(imports.router)
api_router.include_router(reconciliation.router)
api_router.include_router(exceptions.router)
api_router.include_router(approvals.router)
api_router.include_router(carryovers.router)
api_router.include_router(audit_logs.router)
api_router.include_router(analytics.router)
api_router.include_router(connectors.router)
api_router.include_router(webhooks.router)
api_router.include_router(archives.router)
