"""Cryptographic primitives: Argon2id, MultiFernet key protection, RSA/JWK signing, and opaque refresh tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from typing import Any
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings, parse_fernet_keys_csv
from app.core.exceptions import IAMError, ValidationError

_ph = PasswordHasher()


def hash_password(plain_password: str) -> str:
    return _ph.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


_DUMMY_PASSWORD_HASH = hash_password("eaop-iam-dummy-constant-time-check")


def verify_dummy_password(plain_password: str) -> None:
    """Constant-time dummy check to eliminate timing side-channels and user enumeration."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def validate_password_strength(password: str, policy: dict[str, Any] | None = None) -> None:
    """Enforce tenant-configurable minimum password complexity policy."""
    pol = policy or {}
    min_len = int(pol.get("password_min_length", 8))
    require_upper = bool(pol.get("password_require_upper", True))
    require_lower = bool(pol.get("password_require_lower", True))
    require_digit = bool(pol.get("password_require_digit", True))
    require_special = bool(pol.get("password_require_special", False))

    if len(password) < min_len:
        raise ValidationError(f"Password must be at least {min_len} characters long")
    if require_upper and not re.search(r"[A-Z]", password):
        raise ValidationError("Password must include at least one uppercase letter")
    if require_lower and not re.search(r"[a-z]", password):
        raise ValidationError("Password must include at least one lowercase letter")
    if require_digit and not re.search(r"[0-9]", password):
        raise ValidationError("Password must include at least one digit")
    if require_special and not re.search(r"[^A-Za-z0-9]", password):
        raise ValidationError("Password must include at least one special character")


def _derive_dev_fernet_key(issuer: str) -> bytes:
    digest = hashlib.sha256(f"eaop-iam-dev-key-encryptor:{issuer}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _get_key_fernet(override_keys_csv: str | None = None) -> MultiFernet:
    settings = get_settings()
    raw = override_keys_csv if override_keys_csv is not None else settings.KEY_ENCRYPTION_KEY
    if raw and raw.strip():
        return MultiFernet([Fernet(k) for k in parse_fernet_keys_csv(raw)])
    if settings.APP_ENV.lower() in ("development", "testing"):
        return MultiFernet([Fernet(_derive_dev_fernet_key(settings.IAM_ISSUER))])
    raise RuntimeError("KEY_ENCRYPTION_KEY must be configured outside development/testing")


def encrypt_private_pem(private_pem: str, *, keys_csv: str | None = None) -> str:
    mf = _get_key_fernet(keys_csv)
    return mf.encrypt(private_pem.encode("utf-8")).decode("ascii")


def decrypt_private_pem(encrypted_pem: str, *, keys_csv: str | None = None) -> str:
    mf = _get_key_fernet(keys_csv)
    try:
        return mf.decrypt(encrypted_pem.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise IAMError(
            "SIGNING_KEY_DECRYPT_FAILED_500",
            "Unable to decrypt IAM signing key",
            status_code=500,
        ) from exc


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def generate_rsa_signing_keypair(*, kid: str, key_bits: int = 2048) -> tuple[str, dict[str, Any]]:
    """Generate an RSA private PEM and its RFC 7517 public JWK representation."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=key_bits)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")

    pub_nums = private_key.public_key().public_numbers()
    public_jwk: dict[str, Any] = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": kid,
        "n": _b64url_uint(pub_nums.n),
        "e": _b64url_uint(pub_nums.e),
    }
    return private_pem, public_jwk


def generate_refresh_token(tenant_id: UUID) -> tuple[str, str]:
    """Generate opaque refresh token with tenant UUID routing hint + 256-bit secret.

    Format: rt1.<tenant_id_hex>.<random_43_chars>
    Only the SHA-256 hash of the entire token is ever stored in PostgreSQL.
    """
    secret_part = secrets.token_urlsafe(32)
    raw_token = f"rt1.{tenant_id.hex}.{secret_part}"
    return raw_token, hash_refresh_token(raw_token)


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def parse_refresh_token_tenant_id(raw_token: str) -> UUID | None:
    parts = (raw_token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != "rt1" or len(parts[1]) != 32 or len(parts[2]) < 32:
        return None
    try:
        return UUID(hex=parts[1])
    except ValueError:
        return None


def compute_permissions_version(permissions: list[str] | set[str] | frozenset[str]) -> str:
    """Compute deterministic 8-hex-char fingerprint of an effective permission set."""
    canonical = ",".join(sorted(set(permissions)))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
