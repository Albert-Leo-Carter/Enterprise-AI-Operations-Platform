# EAOP 安全与合规架构（Security Architecture）

> 本文档覆盖身份认证、多租户隔离、权限与职责分离（SoD）、密钥与网络安全、防篡改审计及研发安全基线，严格区分 **已实现** 与 **未来规划**。

---

## 1. 纵深防御架构（已实现于 ReconcileX V1.2.1）

| 防御层级 | 安全机制 | 当前状态 | 实测基线 |
| :--- | :--- | :--- | :--- |
| **网络与网关层** | Nginx 隔离内网指标端点（`:8088/metrics -> 403`）；PG16 与 Redis 7 仅绑定 `127.0.0.1`；安全响应头（`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff`） | **已实现** | 生产联调实测外网 `/metrics` 返回 `403` |
| **身份认证与会话** | Argon2id 密码哈希 + 防用户枚举恒定时间校验；JWT 携带 `jti` 并基于 Redis 共享吊销（登出即时失效）；登录与写接口基于 Redis 共享限流 | **已实现** | 自动化安全用例与多 Worker 实测通过 |
| **生产环境启动强校验** | `APP_ENV=production` 强制禁用 `/auth/bootstrap-tenant` 与匿名注册，强校验 `SECRET_KEY` 与 `CREDENTIALS_ENCRYPTION_KEY` 强度；平台初始化仅通过管理员 CLI 执行 | **已实现** | `validate_runtime_security` 启动强制拦截 |
| **RBAC 与职责分离（SoD）** | 7 类内置角色（`TENANT_ADMIN`、`RECON_OPERATOR`、`FINANCE_APPROVER`、`SENIOR_APPROVER`、`OPS_VIEWER`、`AUDITOR`、`SYSTEM_AI_AGENT`）；提单人不可自审；高风险（`> ¥50,000` 或 `TRIGGER_ERP_SYNC`）强制 L1+L2 双人异人复核；管理员与审计员仅可只读监管审批队列，严禁执行批准/驳回 | **已实现** | 前后端双重权限拦截 + 完整 SoD 回归用例 |
| **数据库多租户强隔离** | PostgreSQL 16 非超级用户角色分离（`reconcilex_owner` 仅执行迁移，`reconcilex_app` 仅执行运行期 CRUD 且 `NOBYPASSRLS`）；**29 张租户业务表全部强制 `FORCE ROW LEVEL SECURITY`** | **已实现** | 实库 `test_pg16_live_rls.py` 跨租户读写零越界 |
| **账本与审计不可篡改** | 数据库级 `BEFORE UPDATE OR DELETE` 触发器（5 个 `trg_*_append_only` 全部 `ENABLED`）保护 `standardized_transactions`、`audit_logs`、`approval_records`、`batch_approval_records`、`reverification_runs`；`cold_archive_records` 对应用角色收回 `DELETE` 权限 | **已实现** | 实库触发器篡改拦截测试通过 |
| **凭据加密与外部调用防护** | 连接器密码/SSH 私钥/API Token/Webhook Secret 采用 **MultiFernet 对称加密**落库（支持零停机密钥轮换），接口回显全脱敏；HTTP API 拉取内置 **SSRF 私网阻断**；SFTP 强制路径穿越拦截与主机指纹固定；Webhook 采用 **HMAC-SHA256 + ±300s 防重放 + 事件幂等** | **已实现** | V1.2 自动化连接器安全测试套件全部通过 |

---

## 2. 仓库与研发安全红线（EAOP Monorepo 全局生效）

1. **严禁提交任何真实凭据**：`.env`、数据库真实密码、JWT Secret、Fernet Key、LLM API Key、SSH 私钥、本地 SQLite/Parquet 运行数据均由根目录 `.gitignore` 强制排除，且每次提交前须执行敏感信息扫描。
2. **禁止跳过安全边界**：任何测试、脚本或新子系统不得以 `BYPASSRLS` 超级用户运行业务流量，不得通过删除/屏蔽安全测试用例规避失败。
3. **非 root 容器运行**：后端与 Worker 镜像统一以非 root 用户（UID `10001`）运行，遵循最小权限原则。

---

## 3. 集团统一身份认证与权限中心安全基线（已实现于 Phase 2 `platform/iam/`）

| 防御层级 | 安全机制 | 当前状态 | 实测基线 |
| :--- | :--- | :--- | :--- |
| **非对称令牌与零共享私钥** | RS256 非对称签名 + `/.well-known/jwks.json` 公钥分发与零停机 `kid` 轮换；私钥以 MultiFernet 加密落库；Access Token 默认 15 分钟且严禁含密码/邮箱/大权限数组 | **已实现** | 自动化安全测试 + 虚拟机 `/health/ready` 与 JWKS 实测通过 |
| **Refresh Token 重放熔断** | 不透明随机令牌（仅存 SHA-256 哈希）+ 一次性轮换；检测到已轮换令牌被重放立即熔断吊销全 `token_family_id` 并写 `TOKEN_REUSE_ALERT` | **已实现** | 自动化渗透测试通过 |
| **三级租户单向隔离** | `PLATFORM` / `GROUP_HQ` / `SUBSIDIARY` 严格分层：仅总部授权人员可向子公司无感切换（只读监管视角）；子公司严禁跨子公司查看或切换（`403` 硬拦截 + 审计） | **已实现** | 自动化权限与隔离测试通过 |
| **集团↔子公司人员调动闭环** | 子公司 `SUBSIDIARY_HR_LIAISON` 提报、集团 `GROUP_HR_APPROVER` 审批（SoD 禁自批）；降职/空降至子公司强制撤出全部集团权限与切换权，批准瞬间递增 `token_version` 并吊销旧会话 | **已实现** | 端到端升职/降职空降/跨子公司调动用例实测通过 |
| **IAM 数据库级隔离与防篡改** | 独立 `eaop_iam` 库双非超管角色（`NOBYPASSRLS`）；**11 张租户表强制 `FORCE ROW LEVEL SECURITY`**（含跨级审批表精细策略）+ **2 个 Append-Only 触发器**保护 `iam_login_logs` 与 `iam_audit_logs` | **已实现** | CentOS 虚拟机 PG16 + Redis 7 实库 `test_pg16_live_rls_iam.py` 2/2 通过 |

---

## 4. 安全架构演进（未来规划）

- **联邦身份与 MFA（`platform/iam/` 演进）**：对接企业外部 IdP（LDAP / SAML 2.0 / OIDC）、TOTP/WebAuthn MFA 多因素认证。
- **KMS / Vault 密钥托管（`infrastructure/`）**：将 MultiFernet 主密钥与数据库动态凭据交由集团 KMS / HashiCorp Vault 托管并自动轮换。
- **SIEM 安全事件联动与 DLP**：将 `PERMISSION_DENIED`、冷归档校验告警、Webhook 验签失败等高危审计事件实时推送至集团安全运营中心。
- **供应链安全 CI**：在 `.github/workflows/` 中增加依赖漏洞扫描（`pip-audit` / `npm audit`）、SAST 与 Secret Scanning 门禁。
