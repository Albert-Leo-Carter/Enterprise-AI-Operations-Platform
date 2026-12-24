from fastapi import APIRouter

from app.api.v1 import admin, analytics, invoke

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(admin.router)
api_router.include_router(invoke.router)
api_router.include_router(analytics.router)
