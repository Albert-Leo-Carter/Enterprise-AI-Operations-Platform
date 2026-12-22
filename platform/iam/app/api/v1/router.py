from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import audit, auth, internal, orgs, personnel_changes, rbac, tenants, users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(tenants.router)
api_router.include_router(orgs.router)
api_router.include_router(users.router)
api_router.include_router(rbac.router)
api_router.include_router(personnel_changes.router)
api_router.include_router(audit.router)
api_router.include_router(internal.router)
