"""EAOP Tool Registry domain package: OpenAPI/MCP contracts, IAM secondary authz, and Fail-Closed rate limiting."""

from eaop_tool_registry.contracts import (
    TOOL_PROTOCOLS,
    TOOL_RISK_LEVELS,
    ToolAuthorizationDecision,
    evaluate_tool_authorization,
    validate_tool_contract,
)
from eaop_tool_registry.rate_limiter import RateLimitResult, RateLimiterUnavailableError, ToolRateLimiter

__all__ = [
    "RateLimitResult",
    "RateLimiterUnavailableError",
    "TOOL_PROTOCOLS",
    "TOOL_RISK_LEVELS",
    "ToolAuthorizationDecision",
    "ToolRateLimiter",
    "evaluate_tool_authorization",
    "validate_tool_contract",
]
