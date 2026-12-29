"""Aggregated `/api/v1` router for EAOP M6."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import knowledge_bases, memories, rag, tool_registry

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(knowledge_bases.router)
api_router.include_router(rag.router)
api_router.include_router(memories.router)
api_router.include_router(tool_registry.router)
