# 统一身份认证（Auth）

> **当前状态**：已实现（Phase 2）— 已按模块化单体架构整合实现于 [platform/iam/](../iam/)（`domains/auth_service.py`、`domains/signing_service.py`）。

提供集团统一账密登录（Argon2id + 防用户枚举恒定时间校验 + Redis 限流与账号锁定）、RS256 非对称签名与 `/.well-known/jwks.json` 零停机密钥轮换、极简无 PII Access Token、Refresh Token 一次性轮换与重放全族熔断，以及集团总部向子公司单向无感切换能力。
