"""Root v1 API router for EAOP Multi-Agent Orchestration (M5)."""

from fastapi import APIRouter

from app.api.v1.runs import router as runs_router
from app.api.v1.workflows import router as workflows_router

api_router = APIRouter()
api_router.include_router(workflows_router)
api_router.include_router(runs_router)
