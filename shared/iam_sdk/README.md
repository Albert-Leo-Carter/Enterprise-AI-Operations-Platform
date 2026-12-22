# EAOP Shared IAM SDK (`shared/iam_sdk`)

> **当前状态**：已实现（Phase 2）— 供 `apps/reconcilex/` 及未来所有集团业务子系统统一接入 EAOP IAM。

## 核心能力

- `JWKSClient`：从 `/.well-known/jwks.json` 拉取并缓存 RS256 公钥，支持 `kid` 自动刷新与零停机密钥轮换验签。
- `IAMVerifier`：本地 RS256 验签 + Redis 7 共享吊销（`jti` / `sid` / `token_version`）校验 + `/api/v1/internal/users/{id}/effective-authz` 实时权限解析与短时缓存。
- `compat.py`：提供 ReconcileX V1.x 权限码与 EAOP IAM 标准 `<app_code>:<resource>:<action>` 权限码的无损双向映射。
