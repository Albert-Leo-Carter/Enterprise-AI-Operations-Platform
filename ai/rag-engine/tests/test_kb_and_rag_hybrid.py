"""Unit & integration tests for Knowledge Base ingestion, Hybrid BM25+Vector RRF RAG, ACL pre-filtering & M3 bridge."""

from __future__ import annotations

import httpx
import pytest

from app.clients.model_gateway import ModelGatewayClient, set_model_gateway_client_for_tests


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_kb_ingest_idempotent_and_hybrid_rag_rrf_citations(m6_env):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    t_user1 = m6_env["tokens"]["a_user1"]

    # 1. Create TENANT_ALL Knowledge Base
    kb_resp = await client.post(
        "/api/v1/ai/knowledge-bases",
        headers=_auth(t_admin),
        json={
            "code": "finance-sop",
            "name": "Enterprise Finance SOP",
            "visibility_scope": "TENANT_ALL",
            "chunk_size": 300,
            "chunk_overlap": 40,
        },
    )
    assert kb_resp.status_code == 200
    kb_id = kb_resp.json()["data"]["id"]

    # 2. Ingest Markdown document with structured headings
    md_doc = (
        "# ReconcileX Matching Policy\n"
        "Order voucher code RX-2026-8899 requires three-way matching between ERP ledger, bank statement, and payment gateway.\n\n"
        "# Exception Escalation\n"
        "Any discrepancy exceeding 50000 CNY must be escalated to Finance Approver within 24 hours.\n"
    )
    doc_resp1 = await client.post(
        f"/api/v1/ai/knowledge-bases/{kb_id}/documents",
        headers=_auth(t_admin),
        json={"filename": "reconcile_policy.md", "content": md_doc},
    )
    assert doc_resp1.status_code == 200
    doc1 = doc_resp1.json()["data"]
    assert doc1["status"] == "INDEXED"
    assert doc1["chunk_count"] >= 2

    # 3. SHA-256 idempotent deduplication returns existing document without duplicating chunks
    doc_resp2 = await client.post(
        f"/api/v1/ai/knowledge-bases/{kb_id}/documents",
        headers=_auth(t_admin),
        json={"filename": "reconcile_policy.md", "content": md_doc},
    )
    assert doc_resp2.status_code == 200
    assert doc_resp2.json()["data"]["id"] == doc1["id"]

    # 4. Hybrid RAG query (BM25 exact code RX-2026-8899 + vector + RRF + Rerank + mandatory citations)
    rag_resp = await client.post(
        "/api/v1/ai/rag/query",
        headers=_auth(t_user1),
        json={
            "query": "RX-2026-8899 three-way matching bank statement 13800138000",
            "top_k": 3,
            "use_rerank": True,
        },
    )
    assert rag_resp.status_code == 200
    rag_data = rag_resp.json()["data"]
    assert rag_data["rerank_used"] is True
    assert len(rag_data["citations"]) >= 1
    top_cit = rag_data["citations"][0]
    assert top_cit["citation_id"] == "cit_1"
    assert top_cit["kb_id"] == kb_id
    assert top_cit["document_id"] == doc1["id"]
    assert top_cit["filename"] == "reconcile_policy.md"
    assert top_cit["section_title"] == "ReconcileX Matching Policy"
    assert top_cit["bm25_rank"] is not None
    assert top_cit["rrf_score"] > 0
    assert top_cit["rerank_score"] is not None
    assert "RX-2026-8899" in top_cit["snippet"]

    # 5. Verify Append-Only RAG query audit redacted PII (phone 13800138000)
    audit_resp = await client.get("/api/v1/ai/rag/audits", headers=_auth(t_admin))
    assert audit_resp.status_code == 200
    audits = audit_resp.json()["data"]
    assert len(audits) == 1
    assert "13800138000" not in audits[0]["query_redacted"]
    assert "[REDACTED_PHONE]" in audits[0]["query_redacted"]


@pytest.mark.asyncio
async def test_rag_prefilter_org_role_doc_and_cross_tenant_isolation(m6_env):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    t_fin = m6_env["tokens"]["a_user1"]  # org-fin
    t_hr = m6_env["tokens"]["a_user2"]   # org-hr
    t_beta = m6_env["tokens"]["b_admin"]  # Tenant B

    # Create ORG_SCOPED KB for org-fin only
    kb_resp = await client.post(
        "/api/v1/ai/knowledge-bases",
        headers=_auth(t_admin),
        json={
            "code": "fin-secret",
            "name": "Finance Restricted KB",
            "visibility_scope": "ORG_SCOPED",
            "allowed_org_ids": ["org-fin"],
        },
    )
    kb_id = kb_resp.json()["data"]["id"]

    # Ingest doc accessible to org-fin, and another doc with document-level role override
    await client.post(
        f"/api/v1/ai/knowledge-bases/{kb_id}/documents",
        headers=_auth(t_admin),
        json={"filename": "q4_budget.txt", "content": "Q4 confidential finance treasury allocation target is 99M."},
    )
    await client.post(
        f"/api/v1/ai/knowledge-bases/{kb_id}/documents",
        headers=_auth(t_admin),
        json={
            "filename": "board_only.txt",
            "content": "Board merger project TITAN secret valuation 500M.",
            "visibility_override": {"allowed_role_codes": ["TENANT_ADMIN"]},
        },
    )

    # org-fin user sees q4_budget but NOT board_only
    fin_q1 = await client.post("/api/v1/ai/rag/query", headers=_auth(t_fin), json={"query": "treasury allocation 99M"})
    assert len(fin_q1.json()["data"]["citations"]) == 1
    assert fin_q1.json()["data"]["citations"][0]["filename"] == "q4_budget.txt"

    fin_q2 = await client.post("/api/v1/ai/rag/query", headers=_auth(t_fin), json={"query": "project TITAN valuation"})
    assert all(c["filename"] != "board_only.txt" for c in fin_q2.json()["data"]["citations"])

    # org-hr user is pre-filtered out of the entire KB -> 0 authorized_kb_ids & 0 citations
    hr_q = await client.post("/api/v1/ai/rag/query", headers=_auth(t_hr), json={"query": "treasury allocation 99M"})
    assert hr_q.json()["data"]["authorized_kb_ids"] == []
    assert hr_q.json()["data"]["citations"] == []

    # Tenant B admin cannot see Tenant A's KB or query its chunks
    beta_list = await client.get("/api/v1/ai/knowledge-bases", headers=_auth(t_beta))
    assert beta_list.json()["data"] == []
    beta_q = await client.post("/api/v1/ai/rag/query", headers=_auth(t_beta), json={"query": "treasury allocation 99M"})
    assert beta_q.json()["data"]["citations"] == []


@pytest.mark.asyncio
async def test_m3_model_gateway_http_embeddings_and_rerank_bridge(m6_env):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    calls: list[str] = []

    def _m3_handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.headers.get("Authorization") == f"Bearer {t_admin}"
        if request.url.path == "/api/v1/ai/embeddings":
            body = request.read()
            import json
            n = len(json.loads(body)["inputs"])
            return httpx.Response(200, json={"code": "OK", "data": {"embeddings": [[0.5, 0.5, 0.5, 0.5] for _ in range(n)]}})
        if request.url.path == "/api/v1/ai/rerank":
            return httpx.Response(200, json={"code": "OK", "data": {"results": [{"index": 0, "relevance_score": 0.98}]}})
        return httpx.Response(404)

    set_model_gateway_client_for_tests(
        ModelGatewayClient(base_url="http://m3-gw.test", http_transport=httpx.MockTransport(_m3_handler))
    )

    kb = (
        await client.post(
            "/api/v1/ai/knowledge-bases",
            headers=_auth(t_admin),
            json={"code": "m3-bridge", "name": "M3 Bridge KB"},
        )
    ).json()["data"]
    await client.post(
        f"/api/v1/ai/knowledge-bases/{kb['id']}/documents",
        headers=_auth(t_admin),
        json={"filename": "m3.txt", "content": "M3 Model Gateway unified embeddings and rerank test."},
    )
    rag = await client.post("/api/v1/ai/rag/query", headers=_auth(t_admin), json={"query": "unified embeddings"})
    assert rag.status_code == 200
    assert rag.json()["data"]["citations"][0]["rerank_score"] == 0.98
    assert "/api/v1/ai/embeddings" in calls
    assert "/api/v1/ai/rerank" in calls
