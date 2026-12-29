"""Tests for `data/metadata/` (catalog, PII tags, version tracking, search) and `data/governance/` (classification, masking, share evaluation, audit)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from app.core.ids import utcnow


@pytest.mark.asyncio
async def test_metadata_catalog_version_tracking_and_search(data_env):
    client = data_env["client"]
    token = data_env["mint"](tenant_id=uuid4(), user_id=uuid4(), roles=["DATA_STEWARD"])
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Register asset with PII fields
    create_resp = await client.post(
        "/api/v1/data/metadata/assets",
        headers=headers,
        json={
            "database_name": "eaop_finance",
            "schema_name": "public",
            "table_name": "customer_orders",
            "asset_type": "TABLE",
            "domain": "finance",
            "business_owner": "alice.finance@eaop.com",
            "pii_level": "RESTRICTED_PII",
            "description": "Core finance customer order ledger",
            "tags": ["tier1", "sox", "finance"],
            "fields": [
                {"field_name": "order_id", "data_type": "UUID", "nullable": False, "is_primary_key": True},
                {"field_name": "customer_phone", "data_type": "VARCHAR(32)", "pii_tag": "PHONE", "sensitivity_level": "RESTRICTED_PII"},
                {"field_name": "amount", "data_type": "NUMERIC(18,6)", "nullable": False},
            ],
        },
    )
    assert create_resp.status_code == 200
    asset = create_resp.json()["data"]
    assert asset["asset_qualified_name"] == "eaop_finance.public.customer_orders"
    assert asset["current_version"] == 1
    assert len(asset["fields"]) == 3
    asset_id = asset["id"]

    # 2. Update asset schema -> version increments to 2
    upd_resp = await client.put(
        f"/api/v1/data/metadata/assets/{asset_id}",
        headers=headers,
        json={
            "change_summary": "Add customer_email column",
            "fields": [
                {"field_name": "order_id", "data_type": "UUID", "nullable": False, "is_primary_key": True},
                {"field_name": "customer_phone", "data_type": "VARCHAR(32)", "pii_tag": "PHONE", "sensitivity_level": "RESTRICTED_PII"},
                {"field_name": "customer_email", "data_type": "VARCHAR(128)", "pii_tag": "EMAIL", "sensitivity_level": "CONFIDENTIAL"},
                {"field_name": "amount", "data_type": "NUMERIC(18,6)", "nullable": False},
            ],
        },
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["data"]["current_version"] == 2
    assert len(upd_resp.json()["data"]["fields"]) == 4

    # 3. Verify version history
    vers_resp = await client.get(f"/api/v1/data/metadata/assets/{asset_id}/versions", headers=headers)
    assert vers_resp.status_code == 200
    versions = vers_resp.json()["data"]
    assert [v["version_number"] for v in versions] == [2, 1]
    assert len(versions[0]["schema_snapshot"]["fields"]) == 4
    assert len(versions[1]["schema_snapshot"]["fields"]) == 3

    # 4. Search by keyword / domain / pii_level
    search_resp = await client.get(
        "/api/v1/data/metadata/assets",
        headers=headers,
        params={"keyword": "customer_orders", "domain": "finance", "pii_level": "RESTRICTED_PII"},
    )
    assert search_resp.status_code == 200
    assert len(search_resp.json()["data"]) == 1


@pytest.mark.asyncio
async def test_governance_classification_masking_and_cross_tenant_share_evaluation(data_env):
    client = data_env["client"]
    owner_tid = uuid4()
    target_tid = uuid4()
    token = data_env["mint"](tenant_id=owner_tid, user_id=uuid4(), roles=["DATA_STEWARD"])
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Create classification policy
    cls_resp = await client.post(
        "/api/v1/data/governance/classification-policies",
        headers=headers,
        json={
            "policy_code": "cls_phone_pii",
            "name": "Phone Number PII",
            "field_pattern": r".*phone.*|.*mobile.*",
            "sensitivity_level": "RESTRICTED_PII",
            "pii_tag": "PHONE",
            "default_masking_strategy": "PARTIAL_MASK",
        },
    )
    assert cls_resp.status_code == 200

    # 2. Create masking rules (PARTIAL_MASK + HASH_SHA256)
    m1 = await client.post(
        "/api/v1/data/governance/masking-rules",
        headers=headers,
        json={
            "rule_code": "mask_phone",
            "name": "Partial Mask Phone",
            "target_field": "customer_phone",
            "strategy": "PARTIAL_MASK",
        },
    )
    assert m1.status_code == 200

    m2 = await client.post(
        "/api/v1/data/governance/masking-rules",
        headers=headers,
        json={
            "rule_code": "mask_id_hash",
            "name": "Hash National ID",
            "target_field": "id_card",
            "strategy": "HASH_SHA256",
        },
    )
    assert m2.status_code == 200

    # 3. Preview masking (verifies explicit rules + baseline eaop_platform_core.redaction on email/JWT)
    prev = await client.post(
        "/api/v1/data/governance/masking/preview",
        headers=headers,
        json={
            "records": [
                {
                    "customer_phone": "13812345678",
                    "id_card": "110101199001011234",
                    "note": "Contact user@example.com for details",
                    "amount": "100.250000",
                }
            ]
        },
    )
    assert prev.status_code == 200
    masked = prev.json()["data"]["records"][0]
    assert masked["customer_phone"] == "13*******78"
    assert masked["id_card"].startswith("sha256:")
    assert "[REDACTED_EMAIL]" in masked["note"]
    assert masked["amount"] == "100.250000"

    # 4. Cross-tenant share policy & evaluation
    share_resp = await client.post(
        "/api/v1/data/governance/share-policies",
        headers=headers,
        json={
            "policy_code": "share_orders_to_sub_b",
            "asset_qualified_name": "eaop_finance.public.customer_orders",
            "target_tenant_id": str(target_tid),
            "allowed_fields": ["order_id", "amount"],
            "require_masking": True,
            "purpose": "Group consolidated analytics",
            "expires_at": (utcnow() + timedelta(days=30)).isoformat(),
        },
    )
    assert share_resp.status_code == 200

    # Allowed subset of fields -> ALLOW
    eval_allow = await client.post(
        "/api/v1/data/governance/share-policies/evaluate",
        headers=headers,
        json={
            "asset_qualified_name": "eaop_finance.public.customer_orders",
            "target_tenant_id": str(target_tid),
            "requested_fields": ["order_id", "amount"],
        },
    )
    assert eval_allow.status_code == 200
    assert eval_allow.json()["data"]["decision"] == "ALLOW"
    assert eval_allow.json()["data"]["allowed"] is True

    # Requesting unapproved PII field -> DENY
    eval_deny = await client.post(
        "/api/v1/data/governance/share-policies/evaluate",
        headers=headers,
        json={
            "asset_qualified_name": "eaop_finance.public.customer_orders",
            "target_tenant_id": str(target_tid),
            "requested_fields": ["order_id", "customer_phone"],
        },
    )
    assert eval_deny.status_code == 200
    assert eval_deny.json()["data"]["decision"] == "DENY"
    assert eval_deny.json()["data"]["denied_fields"] == ["customer_phone"]

    # 5. Governance append-only audit trail recorded all events
    audits = await client.get("/api/v1/data/governance/audit-events", headers=headers)
    assert audits.status_code == 200
    assert len(audits.json()["data"]) >= 6
