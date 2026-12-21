"""Fernet/MultiFernet credential encryption, masking, and Webhook HMAC-SHA256 signing utilities."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import get_settings
from app.core.exceptions import ReconcileXError, UnauthorizedError

WEBHOOK_MAX_SKEW_SECONDS = 300


def _derive_dev_fernet_key(secret_key: str) -> bytes:
    """Deterministic Fernet key derived from SECRET_KEY strictly for dev/testing convenience."""
    digest = hashlib.sha256(f"reconcilex-dev-fernet:{secret_key}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def validate_fernet_keys_csv(raw_keys: str) -> list[bytes]:
    """Parse comma-separated Fernet keys (first key encrypts, all keys decrypt for rotation)."""
    parts = [p.strip() for p in (raw_keys or "").split(",") if p.strip()]
    if not parts:
        raise ValueError("CREDENTIALS_ENCRYPTION_KEY is empty")
    keys: list[bytes] = []
    for p in parts:
        kb = p.encode("utf-8")
        # Validate exact Fernet key format (32 url-safe base64 bytes)
        Fernet(kb)
        keys.append(kb)
    return keys


def _get_multi_fernet(override_keys_csv: str | None = None) -> MultiFernet:
    settings = get_settings()
    raw = override_keys_csv if override_keys_csv is not None else settings.CREDENTIALS_ENCRYPTION_KEY
    if raw and raw.strip():
        keys = validate_fernet_keys_csv(raw)
        return MultiFernet([Fernet(k) for k in keys])

    if settings.APP_ENV.lower() in ("development", "testing"):
        return MultiFernet([Fernet(_derive_dev_fernet_key(settings.SECRET_KEY))])

    raise RuntimeError("CREDENTIALS_ENCRYPTION_KEY must be configured outside development/testing")


def generate_fernet_key() -> str:
    return Fernet.generate_key().decode("ascii")


def encrypt_credentials(payload: dict[str, Any], *, keys_csv: str | None = None) -> str:
    """Encrypt a credentials dict into an authenticated Fernet token."""
    clean = {k: v for k, v in (payload or {}).items() if v is not None and v != ""}
    plaintext = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode("utf-8")
    mf = _get_multi_fernet(keys_csv)
    return mf.encrypt(plaintext).decode("ascii")


def decrypt_credentials(token: str | None, *, keys_csv: str | None = None) -> dict[str, Any]:
    """Decrypt a Fernet token back into a dict; fails closed on tampering or wrong key."""
    if not token:
        return {}
    mf = _get_multi_fernet(keys_csv)
    try:
        raw = mf.decrypt(token.encode("ascii"))
    except (InvalidToken, ValueError) as exc:
        raise ReconcileXError(
            "CREDENTIAL_DECRYPT_FAILED_500",
            "Unable to decrypt stored connector credentials",
            status_code=500,
        ) from exc
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def rotate_credentials_token(token: str, *, keys_csv: str | None = None) -> str:
    """Re-encrypt an existing token with the primary (first) key in MultiFernet."""
    mf = _get_multi_fernet(keys_csv)
    return mf.rotate(token.encode("ascii")).decode("ascii")


def mask_credentials_summary(creds: dict[str, Any]) -> dict[str, Any]:
    """Return safe, non-secret metadata describing configured credential fields."""
    summary: dict[str, Any] = {
        "has_password": bool(creds.get("password")),
        "has_private_key": bool(creds.get("private_key")),
        "has_api_token": bool(creds.get("api_token")),
        "has_api_key": bool(creds.get("api_key")),
        "has_webhook_secret": bool(creds.get("webhook_secret")),
    }
    if creds.get("username"):
        summary["username"] = str(creds["username"])
    if creds.get("api_token"):
        tok = str(creds["api_token"])
        summary["api_token_hint"] = f"****{tok[-4:]}" if len(tok) >= 4 else "****"
    if creds.get("api_key"):
        ak = str(creds["api_key"])
        summary["api_key_hint"] = f"****{ak[-4:]}" if len(ak) >= 4 else "****"
    if creds.get("webhook_secret"):
        ws = str(creds["webhook_secret"])
        summary["webhook_secret_prefix"] = f"{ws[:10]}..." if len(ws) >= 12 else "****"
    return summary


def generate_webhook_token() -> str:
    return f"whk_{secrets.token_urlsafe(24)}"


def generate_webhook_secret() -> str:
    return f"whsec_{secrets.token_hex(24)}"


def compute_webhook_signature(secret: str, timestamp: int | str, body_bytes: bytes) -> str:
    body_sha256 = hashlib.sha256(body_bytes).hexdigest()
    signing_input = f"{timestamp}.{body_sha256}".encode("utf-8")
    mac = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
    return f"v1={mac}"


def verify_webhook_signature(
    *,
    secret: str,
    timestamp_header: str | None,
    signature_header: str | None,
    body_bytes: bytes,
    now_epoch: int | None = None,
) -> int:
    """Verify HMAC-SHA256 signature and ±300s anti-replay timestamp window."""
    if not timestamp_header or not signature_header:
        raise UnauthorizedError("Missing X-ReconcileX-Timestamp or X-ReconcileX-Signature header")
    try:
        ts = int(timestamp_header.strip())
    except ValueError as exc:
        raise UnauthorizedError("Invalid X-ReconcileX-Timestamp header") from exc

    now = int(time.time()) if now_epoch is None else int(now_epoch)
    if abs(now - ts) > WEBHOOK_MAX_SKEW_SECONDS:
        raise UnauthorizedError("Webhook timestamp outside allowed ±300s replay window")

    expected = compute_webhook_signature(secret, ts, body_bytes)
    provided = signature_header.strip()
    if not hmac.compare_digest(expected, provided):
        raise UnauthorizedError("Invalid webhook HMAC-SHA256 signature")
    return ts
