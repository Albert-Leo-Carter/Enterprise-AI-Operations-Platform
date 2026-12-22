"""EAOP Group IAM Shared SDK — RS256 JWKS verification, revocation checks, and app permission mapping."""

from eaop_iam_sdk.claims import IAMTokenClaims, VerifiedIdentity
from eaop_iam_sdk.client import IAMVerificationError, IAMVerifier
from eaop_iam_sdk.compat import (
    from_reconcilex_legacy_permission,
    map_iam_permissions_to_reconcilex,
    to_reconcilex_legacy_permission,
)
from eaop_iam_sdk.jwks import JWKSClient

__all__ = [
    "IAMTokenClaims",
    "VerifiedIdentity",
    "IAMVerificationError",
    "IAMVerifier",
    "JWKSClient",
    "to_reconcilex_legacy_permission",
    "from_reconcilex_legacy_permission",
    "map_iam_permissions_to_reconcilex",
]
