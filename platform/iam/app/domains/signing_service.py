"""RS256 asymmetric signing key lifecycle, JWKS publishing, and minimal non-PII JWT issuance/verification."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import secrets
from typing import Any
from uuid import UUID

import jwt
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import (
    decrypt_private_pem,
    encrypt_private_pem,
    generate_rsa_signing_keypair,
)
from app.core.exceptions import UnauthorizedError
from app.core.uuid_utils import generate_uuid7
from app.models.platform import IAMSigningKey


async def ensure_active_signing_key(session: AsyncSession) -> IAMSigningKey:
    """Return the active RS256 signing key, generating one if none exists yet."""
    active = await session.scalar(
        select(IAMSigningKey)
        .where(IAMSigningKey.status == "ACTIVE")
        .order_by(IAMSigningKey.activated_at.desc())
    )
    if active:
        return active

    settings = get_settings()
    now = datetime.now(timezone.utc)
    kid = f"iam-k-{now.strftime('%Y%m%d')}-{secrets.token_hex(4)}"
    private_pem, public_jwk = generate_rsa_signing_keypair(kid=kid, key_bits=settings.RSA_KEY_BITS)
    key_row = IAMSigningKey(
        kid=kid,
        algorithm="RS256",
        public_jwk=public_jwk,
        encrypted_private_pem=encrypt_private_pem(private_pem),
        status="ACTIVE",
        activated_at=now,
    )
    session.add(key_row)
    await session.flush()
    return key_row


async def rotate_signing_key(session: AsyncSession, *, grace_minutes: int = 120) -> IAMSigningKey:
    """Zero-downtime key rotation: demote ACTIVE keys to VERIFY_ONLY and activate a fresh RS256 key."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    retire_after = now + timedelta(minutes=max(grace_minutes, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 2))

    existing_active = (
        await session.execute(select(IAMSigningKey).where(IAMSigningKey.status == "ACTIVE"))
    ).scalars().all()
    for key in existing_active:
        key.status = "VERIFY_ONLY"
        key.retire_after = retire_after

    kid = f"iam-k-{now.strftime('%Y%m%d')}-{secrets.token_hex(4)}"
    private_pem, public_jwk = generate_rsa_signing_keypair(kid=kid, key_bits=settings.RSA_KEY_BITS)
    new_key = IAMSigningKey(
        kid=kid,
        algorithm="RS256",
        public_jwk=public_jwk,
        encrypted_private_pem=encrypt_private_pem(private_pem),
        status="ACTIVE",
        activated_at=now,
    )
    session.add(new_key)
    await session.flush()
    return new_key


async def get_public_jwks(session: AsyncSession) -> dict[str, Any]:
    """Return RFC 7517 JWKS containing all ACTIVE and non-expired VERIFY_ONLY public keys."""
    now = datetime.now(timezone.utc)
    rows = (
        await session.execute(
            select(IAMSigningKey)
            .where(IAMSigningKey.status.in_(("ACTIVE", "VERIFY_ONLY")))
            .order_by(IAMSigningKey.activated_at.desc())
        )
    ).scalars().all()
    keys: list[dict[str, Any]] = []
    for row in rows:
        if row.status == "VERIFY_ONLY" and row.retire_after is not None:
            retire = row.retire_after
            if retire.tzinfo is None:
                retire = retire.replace(tzinfo=timezone.utc)
            if retire <= now:
                continue
        keys.append(dict(row.public_jwk))
    return {"keys": keys}


async def issue_access_token(
    session: AsyncSession,
    *,
    user_id: UUID,
    tenant_id: UUID,
    tenant_code: str,
    tenant_type: str,
    session_id: UUID,
    token_version: int,
    roles: list[str],
    pver: str,
    audiences: list[str],
    primary_org_id: UUID | None = None,
    hq_tenant_id: UUID | None = None,
    expire_minutes: int | None = None,
) -> tuple[str, str, int, int]:
    """Issue a lean, PII-free RS256 Access Token (typ=at+jwt).

    Strictly excludes passwords, secrets, email/phone PII, and unbounded permission lists.
    Returns (encoded_jwt, jti, exp_epoch, expires_in_seconds).
    """
    settings = get_settings()
    signing_key = await ensure_active_signing_key(session)
    private_pem = decrypt_private_pem(signing_key.encrypted_private_pem)

    ttl_min = max(1, min(int(expire_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES), 60))
    now = datetime.now(timezone.utc)
    exp_dt = now + timedelta(minutes=ttl_min)
    jti = str(generate_uuid7())
    aud_list = sorted(set(audiences or ["eaop_iam"]))

    payload: dict[str, Any] = {
        "iss": settings.IAM_ISSUER,
        "sub": str(user_id),
        "aud": aud_list,
        "tid": str(tenant_id),
        "tcode": tenant_code,
        "ttype": tenant_type,
        "oid": str(primary_org_id) if primary_org_id else None,
        "hq_tid": str(hq_tenant_id) if hq_tenant_id else None,
        "sid": str(session_id),
        "jti": jti,
        "ver": int(token_version),
        "roles": sorted(set(roles)),
        "pver": pver,
        "iat": int(now.timestamp()),
        "exp": int(exp_dt.timestamp()),
    }
    token = jwt.encode(
        payload,
        private_pem,
        algorithm="RS256",
        headers={"kid": signing_key.kid, "typ": "at+jwt"},
    )
    return token, jti, int(exp_dt.timestamp()), ttl_min * 60


async def verify_access_token(session: AsyncSession, token: str, *, expected_audience: str = "eaop_iam") -> dict[str, Any]:
    """Verify RS256 Access Token signature, issuer, audience, and required structural claims."""
    settings = get_settings()
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Malformed JWT header") from exc

    if header.get("alg") != "RS256":
        raise UnauthorizedError("Unsupported JWT signing algorithm")
    kid = header.get("kid")
    if not kid:
        raise UnauthorizedError("Missing JWT kid header")

    key_row = await session.scalar(
        select(IAMSigningKey).where(
            IAMSigningKey.kid == kid,
            IAMSigningKey.status.in_(("ACTIVE", "VERIFY_ONLY")),
        )
    )
    if not key_row:
        raise UnauthorizedError("Unknown or retired signing key")

    if key_row.status == "VERIFY_ONLY" and key_row.retire_after is not None:
        retire = key_row.retire_after
        if retire.tzinfo is None:
            retire = retire.replace(tzinfo=timezone.utc)
        if retire <= datetime.now(timezone.utc):
            raise UnauthorizedError("Signing key has expired")

    public_key = RSAAlgorithm.from_jwk(json.dumps(key_row.public_jwk))
    try:
        payload = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            issuer=settings.IAM_ISSUER,
            audience=expected_audience,
            options={"require": ["iss", "sub", "aud", "tid", "tcode", "sid", "jti", "ver", "iat", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Access token has expired", code="TOKEN_EXPIRED_401") from exc
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid access token") from exc

    return payload
