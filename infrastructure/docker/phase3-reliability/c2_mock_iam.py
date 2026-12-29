"""Ephemeral isolated RS256 JWKS & /api/v1/auth/me server strictly for C2 isolated Docker tests.

NEVER deployed to production. Runs only inside isolated `eaop_c2_test_net` so C2 crash/rebuild/rollback
tests exercise real RS256 JWT verification without touching live `eaop-iam-api`.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

app = FastAPI(title="EAOP-C2-Isolated-Mock-IAM")

_KID = "c2-isolated-kid-1"
_PRIV = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUB = _PRIV.public_key().public_numbers()


def _b64u(val: int) -> str:
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


_JWKS = {
    "keys": [
        {
            "kty": "RSA",
            "use": "sig",
            "alg": "RS256",
            "kid": _KID,
            "n": _b64u(_PUB.n),
            "e": _b64u(_PUB.e),
        }
    ]
}

_PROFILES: dict[str, dict[str, Any]] = {}


@app.get("/health/live")
async def health_live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/.well-known/jwks.json")
async def jwks() -> dict[str, Any]:
    return _JWKS


@app.post("/test/mint")
async def mint(body: dict[str, Any]) -> dict[str, Any]:
    tid = str(body.get("tenant_id") or uuid4())
    uid = str(body.get("user_id") or uuid4())
    tcode = str(body.get("tenant_code") or "c2_iso_tenant")
    roles = body.get("roles") or ["TENANT_ADMIN", "GROUP_ADMIN"]
    perms = body.get("permissions") or [
        "ai:model:read",
        "ai:model:manage",
        "ai:model:invoke",
        "ai:provider:manage",
        "ai:key:manage",
        "ai:quota:manage",
        "ai:analytics:read",
        "ai:agent:read",
        "ai:agent:manage",
        "ai:agent:run",
        "ai:agent:approve",
        "ai:tool:manage",
    ]
    now = datetime.now(timezone.utc)
    payload = {
        "iss": "https://iam.eaop.internal",
        "sub": uid,
        "aud": ["eaop_iam", "eaop_console"],
        "tid": tid,
        "tcode": tcode,
        "ttype": "GROUP_HQ",
        "sid": str(uuid4()),
        "roles": roles,
        "ver": 1,
        "pver": "1",
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=2)).timestamp()),
    }
    tok = jwt.encode(payload, _PRIV, algorithm="RS256", headers={"kid": _KID})
    _PROFILES[tok] = {
        "user_id": uid,
        "email": f"c2_{uid[:6]}@eaop.test",
        "display_name": "C2 Isolated Tester",
        "tenant_id": tid,
        "tenant_code": tcode,
        "tenant_type": "GROUP_HQ",
        "roles": roles,
        "permissions": perms,
        "is_hq_supervisory_session": False,
    }
    return {"access_token": tok, "tenant_id": tid, "user_id": uid}


@app.get("/api/v1/auth/me")
async def auth_me(authorization: str | None = Header(default=None)) -> JSONResponse:
    tok = authorization[7:].strip() if authorization and authorization.startswith("Bearer ") else ""
    prof = _PROFILES.get(tok)
    if not prof:
        return JSONResponse(status_code=401, content={"code": "UNAUTHORIZED", "message": "Unknown token"})
    return JSONResponse(status_code=200, content={"code": "OK", "data": prof})
