"""Tests for `data/integration/` (connectors, SSRF blocking, SFTP host key fingerprint, idempotent sync)."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from integration.service import set_outbound_http_transport_for_tests


@pytest.mark.asyncio
async def test_ssrf_blocked_for_http_sftp_and_db_connectors(data_env):
    client = data_env["client"]
    token = data_env["mint"](tenant_id=uuid4(), user_id=uuid4(), roles=["DATA_ENGINEER"])
    headers = {"Authorization": f"Bearer {token}"}

    # 1. HTTP SSRF: cloud metadata / loopback / private IP / .internal
    for bad_url in [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8090/internal",
        "http://10.0.0.5/api/orders",
        "http://iam.eaop.internal/secret",
    ]:
        resp = await client.post(
            "/api/v1/data/integrations/connectors",
            headers=headers,
            json={
                "connector_code": f"bad_{uuid4().hex[:6]}",
                "name": "Bad SSRF HTTP",
                "connector_type": "HTTP",
                "endpoint_url": bad_url,
            },
        )
        assert resp.status_code == 400
        assert resp.json()["code"] == "DATA_SSRF_BLOCKED"

    # 2. SFTP SSRF: private IP blocked
    sftp_ssrf = await client.post(
        "/api/v1/data/integrations/connectors",
        headers=headers,
        json={
            "connector_code": "bad_sftp_ssrf",
            "name": "Bad SFTP",
            "connector_type": "SFTP",
            "endpoint_url": "sftp://192.168.1.10:22/drops",
            "sftp_host_key_fingerprint": "SHA256:abcdef0123456789ABCDEF0123456789abcdef01234",
        },
    )
    assert sftp_ssrf.status_code == 400
    assert sftp_ssrf.json()["code"] == "DATA_SSRF_BLOCKED"

    # 3. DB SSRF: loopback blocked
    db_ssrf = await client.post(
        "/api/v1/data/integrations/connectors",
        headers=headers,
        json={
            "connector_code": "bad_db_ssrf",
            "name": "Bad DB",
            "connector_type": "DB",
            "endpoint_url": "postgresql://127.0.0.1:5432/prod",
            "db_driver": "postgresql",
        },
    )
    assert db_ssrf.status_code == 400
    assert db_ssrf.json()["code"] == "DATA_SSRF_BLOCKED"


@pytest.mark.asyncio
async def test_sftp_host_key_fingerprint_pinning_and_mismatch_rejection(data_env):
    client = data_env["client"]
    token = data_env["mint"](tenant_id=uuid4(), user_id=uuid4(), roles=["DATA_ENGINEER"])
    headers = {"Authorization": f"Bearer {token}"}

    # Missing fingerprint rejected
    missing_fp = await client.post(
        "/api/v1/data/integrations/connectors",
        headers=headers,
        json={
            "connector_code": "sftp_no_fp",
            "name": "Unpinned SFTP",
            "connector_type": "SFTP",
            "endpoint_url": "sftp://sftp.partner-bank.example.com:22/statements",
        },
    )
    assert missing_fp.status_code == 400
    assert missing_fp.json()["code"] == "DATA_SFTP_HOST_KEY_INVALID"

    # Valid pinned SFTP connector succeeds
    pinned_fp = "SHA256:47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU"
    created = await client.post(
        "/api/v1/data/integrations/connectors",
        headers=headers,
        json={
            "connector_code": "sftp_bank_01",
            "name": "Partner Bank SFTP",
            "connector_type": "SFTP",
            "endpoint_url": "sftp://sftp.partner-bank.example.com:22/statements",
            "sftp_host_key_fingerprint": pinned_fp,
            "credentials": {"username": "eaop", "private_key": "SECRET_KEY_MATERIAL"},
        },
    )
    assert created.status_code == 200
    conn_data = created.json()["data"]
    assert conn_data["has_credentials"] is True
    assert "SECRET_KEY_MATERIAL" not in created.text
    conn_id = conn_data["id"]

    # Sync with mismatched presented fingerprint -> rejected (MITM protection)
    mismatch = await client.post(
        f"/api/v1/data/integrations/connectors/{conn_id}/sync",
        headers=headers,
        json={
            "idempotency_key": "sftp-sync-mitm-1",
            "presented_sftp_fingerprint": "SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "sample_records": [{"id": 1}],
        },
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["code"] == "DATA_SFTP_HOST_KEY_INVALID"

    # Sync with matching fingerprint succeeds
    ok_sync = await client.post(
        f"/api/v1/data/integrations/connectors/{conn_id}/sync",
        headers=headers,
        json={
            "idempotency_key": "sftp-sync-ok-1",
            "presented_sftp_fingerprint": pinned_fp,
            "sample_records": [{"order_no": "O1", "amount": "120.500000"}, {"order_no": "O2", "amount": "88.000000"}],
        },
    )
    assert ok_sync.status_code == 200
    run_data = ok_sync.json()["data"]
    assert run_data["status"] == "SUCCEEDED"
    assert run_data["records_fetched"] == 2
    assert run_data["idempotent_replay"] is False


@pytest.mark.asyncio
async def test_http_connector_deterministic_idempotent_sync(data_env):
    client = data_env["client"]
    token = data_env["mint"](tenant_id=uuid4(), user_id=uuid4(), roles=["DATA_ENGINEER"])
    headers = {"Authorization": f"Bearer {token}"}

    outbound_calls = []

    def _mock_upstream(request: httpx.Request) -> httpx.Response:
        outbound_calls.append(
            {
                "url": str(request.url),
                "idemp": request.headers.get("X-Idempotency-Key"),
            }
        )
        return httpx.Response(200, json={"records": [{"id": "A1"}, {"id": "A2"}, {"id": "A3"}]})

    set_outbound_http_transport_for_tests(httpx.MockTransport(_mock_upstream))

    created = await client.post(
        "/api/v1/data/integrations/connectors",
        headers=headers,
        json={
            "connector_code": "erp_http_01",
            "name": "ERP Public API",
            "connector_type": "HTTP",
            "endpoint_url": "https://api.erp-vendor.example.com/v1/orders",
        },
    )
    assert created.status_code == 200
    conn_id = created.json()["data"]["id"]

    # First execution calls outbound HTTP once
    r1 = await client.post(
        f"/api/v1/data/integrations/connectors/{conn_id}/sync",
        headers=headers,
        json={"idempotency_key": "erp-batch-20261229-01"},
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["status"] == "SUCCEEDED"
    assert d1["records_fetched"] == 3
    assert d1["http_status_code"] == 200
    assert d1["idempotent_replay"] is False
    assert len(outbound_calls) == 1
    assert outbound_calls[0]["idemp"] == "erp-batch-20261229-01"

    # Second execution with same idempotency_key MUST replay deterministically without calling upstream again
    r2 = await client.post(
        f"/api/v1/data/integrations/connectors/{conn_id}/sync",
        headers=headers,
        json={"idempotency_key": "erp-batch-20261229-01"},
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["id"] == d1["id"]
    assert d2["checksum_sha256"] == d1["checksum_sha256"]
    assert d2["idempotent_replay"] is True
    assert len(outbound_calls) == 1
