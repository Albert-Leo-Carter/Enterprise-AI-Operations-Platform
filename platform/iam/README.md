# EAOP 集团统一身份认证与权限中心（`platform/iam`）

> **当前状态**：已实现（Phase 2）— 采用模块化单体架构，聚合承接 `auth`、`rbac`、`tenant`、`organization`、`audit` 五大企业基础能力域。

## 核心架构特性

- **三级租户隔离与管控（`PLATFORM` / `GROUP_HQ` / `SUBSIDIARY`）**：
  - **集团总部无感切换**：持 `iam:group:switch_subsidiary` 权限的集团总部成员可在总部与下属子公司之间无感切换（只读监管视角），全程写审计日志。
  - **子公司绝对零越权隔离**：子公司成员严禁跨子公司查看或切换（`403 CROSS_TENANT_SWITCH_FORBIDDEN_403`），数据库层全部 11 张租户隔离表强制 PostgreSQL 16 `ENABLE + FORCE ROW LEVEL SECURITY`。
- **集团总部 ↔ 子公司人员变更对接流**：
  - 子公司专职对接角色 `SUBSIDIARY_HR_LIAISON` 提交申请，集团总部 `GROUP_HR_APPROVER` 审批（严格 SoD 禁止自批）。
  - 支持 `PROMOTE_TO_HQ`（升职进集团）、`DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY`（降职/空降至子公司，**强制撤出全部集团权限与切换权**）、`TRANSFER_BETWEEN_SUBSIDIARIES`（跨子公司平调）与 `ROLE_CHANGE_REQUEST`；审批通过单事务原子生效并立即递增 `token_version` + 吊销旧会话。
- **RS256 非对称令牌与防盗用体系**：
  - 私钥由 `MultiFernet` 加密落库，通过 `/.well-known/jwks.json` 分发公钥支持零停机密钥轮换；Access Token 15 分钟极简无 PII 载荷；Refresh Token SHA-256 哈希存储 + 一次性轮换 + 重放全族熔断。
- **不可篡改审计**：`iam_login_logs` 与 `iam_audit_logs` 挂载 PostgreSQL Append-Only 触发器防止篡改与删除。

## 本地快速测试

```bash
cd platform/iam
alembic upgrade head
pytest -v
```

## 独立容器化启动（不干扰 ReconcileX 容器与数据）

```bash
cd platform/iam
cp .env.example .env   # 填入强随机密码与 Fernet 密钥
docker compose up -d --build
```
