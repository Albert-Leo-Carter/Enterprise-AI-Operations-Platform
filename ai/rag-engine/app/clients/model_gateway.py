"""M3 Model Gateway client for Embeddings & Rerank with `trust_env=False, follow_redirects=False`."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import RagMemoryErrorCode, ServiceUnavailableError

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def tokenize_enterprise_text(text: str) -> list[str]:
    """Mixed CJK character + Latin alphanumeric tokenizer for BM25 and deterministic embeddings."""
    return [tok.lower() for tok in _TOKEN_RE.findall(text or "")]


def deterministic_embedding(text: str, *, dims: int = 64) -> list[float]:
    """Deterministic unit-normalized feature-hashing vector for mock:// / offline tests."""
    vec = [0.0] * dims
    tokens = tokenize_enterprise_text(text)
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "big")
        bucket = h % dims
        sign = 1.0 if ((h >> 8) & 1) == 0 else -1.0
        vec[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return float(dot / (na * nb))


def lexical_overlap_rerank(query: str, documents: list[str], top_n: int) -> list[dict[str, Any]]:
    """Deterministic cross-token coverage reranker fallback when mock:// gateway is active."""
    q_tokens = set(tokenize_enterprise_text(query))
    scored: list[tuple[int, float]] = []
    for idx, doc in enumerate(documents):
        d_tokens = set(tokenize_enterprise_text(doc))
        if not q_tokens or not d_tokens:
            score = 0.0
        else:
            overlap = len(q_tokens & d_tokens)
            coverage = overlap / len(q_tokens)
            jaccard = overlap / len(q_tokens | d_tokens)
            score = round(0.7 * coverage + 0.3 * jaccard, 6)
        scored.append((idx, score))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return [{"index": idx, "relevance_score": score} for idx, score in scored[: max(1, top_n)]]


class ModelGatewayClient:
    """Calls M3 Model Gateway (`/api/v1/ai/embeddings` & `/api/v1/ai/rerank`)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url if base_url is not None else settings.MODEL_GATEWAY_URL).rstrip("/")
        self._http_transport = http_transport

    def _is_mock(self) -> bool:
        return self.base_url.startswith("mock://") or not self.base_url

    async def create_embeddings(
        self,
        *,
        inputs: list[str],
        model_name: str | None = None,
        bearer_token: str = "",
        trace_id: str = "",
        application_id: str = "eaop_rag",
    ) -> list[list[float]]:
        if not inputs:
            return []
        if self._is_mock():
            return [deterministic_embedding(text) for text in inputs]

        settings = get_settings()
        headers = {
            "X-Trace-Id": trace_id,
            "X-EAOP-App-Id": application_id,
        }
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"

        client_kwargs: dict[str, Any] = {
            "timeout": settings.MODEL_GATEWAY_TIMEOUT_SECONDS,
            "trust_env": False,
            "follow_redirects": False,
        }
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport
            client_kwargs["base_url"] = self.base_url
            url = "/api/v1/ai/embeddings"
        else:
            url = f"{self.base_url}/api/v1/ai/embeddings"

        payload = {
            "inputs": inputs,
            "model": model_name or settings.DEFAULT_EMBEDDING_MODEL,
        }
        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code != 200:
                raise ServiceUnavailableError(
                    f"M3 Model Gateway embeddings rejected (HTTP {resp.status_code})",
                    code=RagMemoryErrorCode.UPSTREAM_UNAVAILABLE,
                )
            body = resp.json()
            data = body.get("data", body)
            if isinstance(data, dict) and "embeddings" in data:
                return [[float(v) for v in vec] for vec in data["embeddings"]]
            if isinstance(data, dict) and "data" in data and isinstance(data["data"], list):
                return [[float(v) for v in item["embedding"]] for item in data["data"]]
            raise ServiceUnavailableError("M3 Model Gateway returned unexpected embedding payload")
        except ServiceUnavailableError:
            raise
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                f"M3 Model Gateway embeddings unreachable: {exc.__class__.__name__}",
                code=RagMemoryErrorCode.UPSTREAM_UNAVAILABLE,
            ) from exc

    async def rerank(
        self,
        *,
        query: str,
        documents: list[str],
        top_n: int,
        model_name: str | None = None,
        bearer_token: str = "",
        trace_id: str = "",
        application_id: str = "eaop_rag",
    ) -> list[dict[str, Any]]:
        if not documents:
            return []
        if self._is_mock():
            return lexical_overlap_rerank(query, documents, top_n)

        settings = get_settings()
        headers = {
            "X-Trace-Id": trace_id,
            "X-EAOP-App-Id": application_id,
        }
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"

        client_kwargs: dict[str, Any] = {
            "timeout": settings.MODEL_GATEWAY_TIMEOUT_SECONDS,
            "trust_env": False,
            "follow_redirects": False,
        }
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport
            client_kwargs["base_url"] = self.base_url
            url = "/api/v1/ai/rerank"
        else:
            url = f"{self.base_url}/api/v1/ai/rerank"

        payload = {
            "query": query,
            "documents": documents,
            "top_n": top_n,
            "model": model_name or settings.DEFAULT_RERANK_MODEL,
        }
        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code != 200:
                # Safe deterministic fallback if M3 rerank model is not provisioned
                return lexical_overlap_rerank(query, documents, top_n)
            body = resp.json()
            data = body.get("data", body)
            results = data.get("results") if isinstance(data, dict) else None
            if isinstance(results, list):
                return [
                    {"index": int(r["index"]), "relevance_score": float(r.get("relevance_score", r.get("score", 0.0)))}
                    for r in results
                ]
            return lexical_overlap_rerank(query, documents, top_n)
        except httpx.HTTPError:
            return lexical_overlap_rerank(query, documents, top_n)


_gateway_client: ModelGatewayClient | None = None


def get_model_gateway_client() -> ModelGatewayClient:
    global _gateway_client
    if _gateway_client is None:
        _gateway_client = ModelGatewayClient()
    return _gateway_client


def set_model_gateway_client_for_tests(client: ModelGatewayClient | None) -> None:
    global _gateway_client
    _gateway_client = client
