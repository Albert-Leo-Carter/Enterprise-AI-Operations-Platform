"""MultiFernet API key encryption, key rotation, and strict masking utilities.

Guarantees:
- No plaintext API key is ever persisted in PostgreSQL or emitted in logs/responses.
- Supports seamless master key rotation via comma-separated MultiFernet keys.
"""

from __future__ import annotations

import re

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import get_settings
from app.core.errors import GatewayError, GatewayErrorCategory

_SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{12,}|Bearer\s+[A-Za-z0-9\.\-_]{16,})",
    re.IGNORECASE,
)


def mask_api_key(plaintext: str) -> str:
    clean = (plaintext or "").strip()
    if not clean:
        return "****"
    if len(clean) <= 8:
        return f"{clean[:2]}****"
    prefix = clean[:3] if clean.startswith(("sk-", "ak-", "pk-")) else clean[:2]
    return f"{prefix}****{clean[-4:]}"


def redact_secrets_in_text(text: str) -> str:
    if not text:
        return text
    return _SECRET_PATTERN.sub("[REDACTED_SECRET]", text)


class KeyVault:
    """MultiFernet encryption & rotation service for provider API keys."""

    def __init__(self, keys: list[str] | None = None, *, active_key_id: str | None = None) -> None:
        settings = get_settings()
        resolved = keys if keys is not None else settings.resolve_encryption_keys()
        if not resolved:
            raise ValueError("At least one Fernet master key is required")
        self._fernets = [Fernet(k.encode("ascii")) for k in resolved]
        self._multi = MultiFernet(self._fernets)
        self.active_key_id = active_key_id or settings.GATEWAY_ENCRYPTION_KEY_ID

    def encrypt(self, plaintext: str) -> str:
        clean = (plaintext or "").strip()
        if not clean:
            raise GatewayError("API key cannot be empty", category=GatewayErrorCategory.INVALID_REQUEST_ERROR, status_code=400)
        return self._multi.encrypt(clean.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._multi.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise GatewayError(
                "Failed to decrypt stored provider API key with configured master keys",
                category=GatewayErrorCategory.INTERNAL_ERROR,
                status_code=500,
            ) from exc

    def rotate_ciphertext(self, ciphertext: str) -> str:
        """Re-encrypt an existing ciphertext under the primary (newest) MultiFernet key."""
        try:
            return self._multi.rotate(ciphertext.encode("ascii")).decode("ascii")
        except InvalidToken as exc:
            raise GatewayError(
                "Cannot rotate ciphertext: token cannot be decrypted with current key ring",
                category=GatewayErrorCategory.INTERNAL_ERROR,
                status_code=500,
            ) from exc
