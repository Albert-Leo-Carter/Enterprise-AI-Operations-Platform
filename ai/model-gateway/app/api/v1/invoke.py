"""Unified LLM invocation endpoints (JSON, SSE Streaming, Embeddings, Rerank, OpenAI-compatible)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ChatMessage
from app.core.db import get_db_session
from app.core.iam_auth import GatewayIdentity, require_gateway_permission
from app.schemas.gateway import (
    ApiResponse,
    ChatInvokeRequest,
    EmbeddingInvokeRequest,
    RerankInvokeRequest,
)
from app.services import invocation_service

router = APIRouter(prefix="/ai", tags=["Model Invocation"])


@router.post("/chat/completions")
async def chat_completions(
    request: Request,
    payload: ChatInvokeRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:invoke")),
    session: AsyncSession = Depends(get_db_session),
):
    req_bytes = len(await request.body())
    messages = [
        ChatMessage(role=m.role, content=m.content, name=m.name, tool_call_id=m.tool_call_id)
        for m in payload.messages
    ]
    if payload.stream:
        stream = invocation_service.stream_chat_completion(
            session,
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            application_id=identity.application_id,
            trace_id=request.state.trace_id,
            messages=messages,
            model_name=payload.model,
            model_id=payload.model_id,
            routing_strategy=payload.routing_strategy,
            policy_code=payload.policy_code,
            task_type=payload.task_type,
            required_capabilities=payload.required_capabilities,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
            request_bytes=req_bytes,
            is_disconnected=request.is_disconnected,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    result = await invocation_service.invoke_chat_completion(
        session,
        tenant_id=identity.tenant_id,
        user_id=identity.user_id,
        application_id=identity.application_id,
        trace_id=request.state.trace_id,
        messages=messages,
        model_name=payload.model,
        model_id=payload.model_id,
        routing_strategy=payload.routing_strategy,
        policy_code=payload.policy_code,
        task_type=payload.task_type,
        required_capabilities=payload.required_capabilities,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        tools=payload.tools,
        response_format=payload.response_format,
        preferred_currency=payload.preferred_currency,
        request_bytes=req_bytes,
    )
    return ApiResponse(data=result, trace_id=request.state.trace_id)


@router.post("/embeddings", response_model=ApiResponse[dict[str, object]])
async def create_embeddings(
    request: Request,
    payload: EmbeddingInvokeRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:invoke")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    req_bytes = len(await request.body())
    res = await invocation_service.invoke_embedding(
        session,
        tenant_id=identity.tenant_id,
        user_id=identity.user_id,
        application_id=identity.application_id,
        trace_id=request.state.trace_id,
        inputs=payload.inputs,
        model_name=payload.model,
        dimensions=payload.dimensions,
        request_bytes=req_bytes,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.post("/rerank", response_model=ApiResponse[dict[str, object]])
async def create_rerank(
    request: Request,
    payload: RerankInvokeRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:invoke")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    req_bytes = len(await request.body())
    res = await invocation_service.invoke_rerank(
        session,
        tenant_id=identity.tenant_id,
        user_id=identity.user_id,
        application_id=identity.application_id,
        trace_id=request.state.trace_id,
        query=payload.query,
        documents=payload.documents,
        top_n=payload.top_n,
        model_name=payload.model,
        request_bytes=req_bytes,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)
