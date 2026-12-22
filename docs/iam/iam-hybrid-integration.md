# ReconcileX 接入 EAOP IAM Hybrid 实机集成规范与验证记录

> **文档状态**：已实现并完成 CentOS 虚拟机全栈实机联调与回滚演练（2026-12-22）。当前虚拟机上的 `reconcilex-api` 已正式切换并长期运行于 `AUTH_MODE=hybrid`。

---

## 1. 接入目标与零损边界

ReconcileX 作为 EAOP 首个正式业务子系统，通过 `shared/iam_sdk` 与 `apps/reconcilex/backend/app/core/iam_bridge.py` 接入 `platform/iam` 统一身份认证中心，严格遵循以下零损保护基线：

1. **原有用户 UUIDv7 不变**：保留 ReconcileX 原有 4 个历史租户与全部 16 个有效 Argon2id 用户账号的原始 UUIDv7，避免外键、审计日志与审批记录断链。
2. **原有 Argon2id 密码哈希原样迁移**：同步后的用户无需重置密码即可直接使用原密码登录 EAOP IAM 获取 RS256 令牌。
3. **跨租户重名邮箱零合并（Fail-Closed）**：同步工具 [`platform/iam/app/cli/sync_reconcilex.py`](../../platform/iam/app/cli/sync_reconcilex.py) 强制要求 `--tenant-code` 精准过滤，以 `(tenant_id, user_id)` 作为源身份唯一键，并在目标邮箱已归属其他租户账号时拒绝合并并直接报错终止。
4. **最小网络侵入**：仅对 `reconcilex-api` 单容器挂载外部网络 `eaop_iam_net`（通过 [`apps/reconcilex/docker-compose.iam-hybrid.yml`](../../apps/reconcilex/docker-compose.iam-hybrid.yml) 覆盖编排），其余 8 个 ReconcileX 常驻容器网络拓扑零变更；`8090`/`5433`/`6380` 保持 `127.0.0.1` 仅内网可达。

---

## 2. 双轨认证架构（`AUTH_MODE=hybrid`）

```mermaid
sequenceDiagram
    participant Client as 前端 / API 调用方
    participant RX as reconcilex-api (AUTH_MODE=hybrid)
    participant IAM as eaop-iam-api (eaop_iam_net:8090)
    participant RD as eaop-iam-redis (吊销/Token Version)
    participant PG as reconcilex-postgres (29 表 FORCE RLS)

    Client->>RX: Authorization: Bearer <JWT>
    RX->>RX: 解析 JWT Header (alg)
    alt alg == RS256 (EAOP IAM 令牌)
        RX->>IAM: 拉取/缓存 /.well-known/jwks.json 公钥验签
        RX->>RD: 实时校验 jti / sid 吊销黑名单与 token_version
        RX->>PG: 按 iam_tenant_id + iam_user_id 映射本地租户/用户上下文并启用 PG16 RLS
        RX-->>Client: 按映射后的 ReconcileX 权限码返回业务结果
    else alg == HS256 (ReconcileX 原生令牌)
        RX->>RX: 沿用原有 SECRET_KEY 与本地 Redis 吊销表校验
        RX->>PG: 启用本地租户 PG16 RLS 返回业务结果
    end
```

### 关键配置变量（实机生产口径）

| 环境变量 | 生效值 | 说明 |
| :--- | :--- | :--- |
| `AUTH_MODE` | `hybrid` | 同时兼容本地 HS256 令牌与集团 IAM RS256 令牌；回滚时改为 `local` |
| `EAOP_IAM_BASE_URL` | `http://eaop-iam-api:8090` | 经由 Docker 内部隔离网络 `eaop_iam_net` 访问 |
| `EAOP_IAM_ISSUER` | `eaop-iam` | 强校验 JWT `iss` |
| `EAOP_IAM_AUDIENCE` | `reconcilex` | 强校验 JWT `aud` |
| `EAOP_IAM_REDIS_URL` | `redis://:<password>@eaop-iam-redis:6379/0` | 用于实时校验 `jti`/`sid` 吊销与 `token_version` |
| `EAOP_IAM_INTERNAL_API_KEY` | `<高强度内网密钥>` | 仅用于 `X-EAOP-Internal-Key` 内部鉴权调用，严禁入库 Git |

---

## 3. 数据库增量迁移（`0005_add_iam_identity_mapping`）

- 迁移脚本：[`apps/reconcilex/backend/alembic/versions/0005_add_iam_identity_mapping.py`](../../apps/reconcilex/backend/alembic/versions/0005_add_iam_identity_mapping.py)
- 升级路径：`0004_v121_ops_idx_archive` → `0005_add_iam_identity_mapping`
- 增量变更：
  - `tenants` 表新增可空列 `iam_tenant_id VARCHAR(36)` 及局部唯一索引 `uq_tenants_iam_tenant_id`。
  - `users` 表新增可空列 `iam_user_id VARCHAR(36)` 及复合唯一索引 `uq_users_tenant_iam_user (tenant_id, iam_user_id)`。
- **不修改**原有任何用户的 `id`、`email`、`password_hash`、`role` 及 29 张 `FORCE RLS` 策略。
- **回滚铁律**：业务异常回滚时仅将 `AUTH_MODE` 切回 `local` 并重建 `reconcilex-api`，**严禁**对 `0005` 执行 `alembic downgrade`，禁止删除已回填的身份映射字段。

---

## 4. 精准租户同步策略

实机环境采用分层组织结构并精准同步主业务租户：

```text
PLATFORM (platform)
  └── GROUP_HQ (group_hq)
        ├── prod_v11_1797759816  [已精准同步：4 账号 UUIDv7 + Argon2id 原样保留]
        └── sub_iso_test         [独立隔离测试子公司：用于零越权与调动审批验证]
```

ReconcileX 中其余 3 个历史 E2E 租户（含与 `prod_v11_1797759816` 存在重名邮箱的 `prod_v11_1797759146`）继续保持原有本地认证状态，未经合并、未被删除，且通过同步命令实测确认对重名邮箱触发 Fail-Closed 阻断。

---

## 5. 回滚与恢复操作手册（已实机演练通过）

当发生 JWKS 不可达、Redis 不可用、映射异常或权限异常时：

1. 将运行配置中的 `AUTH_MODE` 从 `hybrid` 改为 `local`。
2. 仅重建 `reconcilex-api` 容器（严禁使用 `down -v`，严禁重建数据库与 Redis 卷）：
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.iam-hybrid.yml up -d --no-deps api
   docker exec reconcilex-nginx nginx -s reload
   ```
3. 核验 `GET /health/ready` 返回 `200`、原有用户 HS256 登录成功、原有业务 API 与 29 表 RLS 正常。
4. 保留数据库 `0005` 字段与已写入的身份映射，待 IAM 问题修复并复测通过后再切回 `AUTH_MODE=hybrid`。
