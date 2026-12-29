"""Aggregate API v1 router for EAOP M7 Observability."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.observability import router as obs_router

api_router = APIRouter()
api_router.include_router(obs_router)
