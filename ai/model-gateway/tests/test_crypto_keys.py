"""Category 10 & 11: MultiFernet encryption, key rotation, master re-encryption, audit logs, and SSRF guard."""

from __future__ import annotations

import socket
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import GatewayError
from app.models.gateway import AIKeyAccessAudit, AIProviderAPIKey
from app.security.crypto import KeyVault, mask_api_key, redact_secrets_in_text
from app.security.ssrf import validate_provider_endpoint
from app.services import registry_service


def test_multifernet_encryption_masking_and_secret_redaction() -> None:
    k1 = Fernet.generate_key().decode("ascii")
    k2 = Fernet.generate_key().decode("ascii")

    vault_v1 = KeyVault([k1], active_key_id="mk-v1")
    secret = "sk-live-enterprise-super-secret-9988"
    ct_v1 = vault_v1.encrypt(secret)
    assert secret not in ct_v1
    assert vault_v1.decrypt(ct_v1) == secret
    assert mask_api_key(secret) == "sk-****9988"

    # MultiFernet with new primary key k2 can still decrypt k1 ciphertext and rotate it cleanly
    vault_v2 = KeyVault([k2, k1], active_key_id="mk-v2")
    assert vault_v2.decrypt(ct_v1) == secret
    ct_v2 = vault_v2.rotate_ciphertext(ct_v1)
    assert ct_v2 != ct_v1

    # After retiring k1, rotated ciphertext decrypts with k2-only vault!
    vault_k2_only = KeyVault([k2], active_key_id="mk-v2")
    assert vault_k2_only.decrypt(ct_v2) == secret
    with pytest.raises(GatewayError):
        vault_k2_only.decrypt(ct_v1)

    redacted = redact_secrets_in_text("Error with Bearer eyJhbGciOiJSUzI1NiJ9.payload.sig and sk-live-1234567890")
    assert "sk-live-1234567890" not in redacted
    assert "eyJhbGciOiJSUzI1NiJ9" not in redacted


@pytest.mark.asyncio
async def test_api_key_lifecycle_rotation_master_reencrypt_and_audit(db_session: AsyncSession, monkeypatch) -> None:
    def _public_dns(_host: str, port: int, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)
    tid = uuid4()
    uid = uuid4()
    k1 = Fernet.generate_key().decode("ascii")
    k2 = Fernet.generate_key().decode("ascii")
    v1 = KeyVault([k1], active_key_id="mk-1")

    provider, key_v1 = await registry_service.create_provider(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        code="openai-prod",
        name="OpenAI Enterprise",
        provider_type="openai",
        base_url="https://api.openai.com/v1",
        api_key="sk-secret-v1-aaaaaa1111",
        vault=v1,
    )
    assert key_v1 is not None
    assert key_v1.key_version == 1
    assert key_v1.status == "ACTIVE"
    assert key_v1.key_masked == "sk-****1111"
    assert "sk-secret-v1" not in key_v1.encrypted_secret

    # Rotate provider API key -> v1 becomes ROTATED, v2 becomes ACTIVE
    key_v2 = await registry_service.add_or_rotate_provider_key(
        db_session,
        tenant_id=tid,
        provider_id=provider.id,
        actor_user_id=uid,
        key_name="q4-rotated",
        plaintext_secret="sk-secret-v2-bbbbbb2222",
        vault=v1,
    )
    assert key_v2.key_version == 2
    assert key_v2.status == "ACTIVE"
    refreshed_v1 = await db_session.get(AIProviderAPIKey, key_v1.id)
    assert refreshed_v1 is not None and refreshed_v1.status == "ROTATED"

    # Re-encrypt all active/rotated keys under new MultiFernet primary key k2
    v2 = KeyVault([k2, k1], active_key_id="mk-2")
    rotated_count = await registry_service.reencrypt_keys_with_primary_master(
        db_session, tenant_id=tid, actor_user_id=uid, vault=v2
    )
    assert rotated_count == 2

    # Decrypt using k2-only vault proves re-encryption succeeded and records DECRYPTED_FOR_CALL audit
    v2_only = KeyVault([k2], active_key_id="mk-2")
    decrypted = await registry_service.decrypt_active_provider_key(
        db_session,
        tenant_id=tid,
        provider_id=provider.id,
        actor_user_id=uid,
        request_id="gwreq-audit-1",
        vault=v2_only,
    )
    assert decrypted == "sk-secret-v2-bbbbbb2222"

    # Revoke active key
    revoked = await registry_service.revoke_provider_key(
        db_session, tenant_id=tid, api_key_id=key_v2.id, actor_user_id=uid
    )
    assert revoked.status == "REVOKED"

    audits = (
        await db_session.scalars(
            select(AIKeyAccessAudit)
            .where(AIKeyAccessAudit.tenant_id == tid)
            .order_by(AIKeyAccessAudit.created_at.asc())
        )
    ).all()
    actions = [a.action for a in audits]
    assert "CREATED" in actions
    assert "ROTATED" in actions
    assert "MASTER_REENCRYPTED" in actions
    assert "DECRYPTED_FOR_CALL" in actions
    assert "REVOKED" in actions


def test_ssrf_blocks_cloud_metadata_and_unauthorized_private_ips() -> None:
    def _public_resolver(_host: str, port: int, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    def _private_dns_resolver(_host: str, port: int, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.42", port))]

    def _mapped_ipv6_resolver(_host: str, port: int, **_kwargs):
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::ffff:127.0.0.1", port, 0, 0))]

    assert (
        validate_provider_endpoint("https://api.openai.com/v1", resolver=_public_resolver)
        == "https://api.openai.com/v1"
    )
    assert validate_provider_endpoint("mock://eaop-local", allow_mock=True) == "mock://eaop-local"

    with pytest.raises(GatewayError):
        validate_provider_endpoint("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(GatewayError):
        validate_provider_endpoint("http://127.0.0.1:5433")
    with pytest.raises(GatewayError):
        validate_provider_endpoint("http://10.0.0.12:8000")
    with pytest.raises(GatewayError):
        validate_provider_endpoint("file:///etc/passwd")
    # MGW-02: DNS resolution blocking private IP & IPv4-mapped IPv6
    with pytest.raises(GatewayError):
        validate_provider_endpoint("https://rebind.evil.example/v1", resolver=_private_dns_resolver)
    with pytest.raises(GatewayError):
        validate_provider_endpoint("https://ipv6-rebind.evil.example/v1", resolver=_mapped_ipv6_resolver)
