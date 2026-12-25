"""Aggregate v1 API router for EAOP Agent Engine."""

from fastapi import APIRouter

from app.api.v1 import agents, runs, tools

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(agents.router)
api_router.include_router(tools.router)
api_router.include_router(runs.router)
