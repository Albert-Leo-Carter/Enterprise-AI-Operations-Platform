# EAOP Phase 2.5 工程质量与实机联调验收报告

- **项目名称**：Enterprise AI Operations Platform（EAOP）
- **阶段范围**：Phase 2.5 — ReconcileX `AUTH_MODE=hybrid` 实机正式接入 + 集团 IAM 可视化管理控制台（`apps/iam-admin/`）建设、独立部署与全栈验收
- **目标仓库**：`https://github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform.git`
- **验收日期**：2026-12-22
- **状态标注规范**：`PASS`（实际执行并验证通过） / `FAIL`（发现未解决缺陷） / `BLOCKED`（因环境或权限无法验证） / `NOT TESTED`（尚未执行）

---

## 一、总体验收摘要表（15 项核心验收域）

| 序号 | 验收域 | 状态 | 实测核心证据摘要 |
| :---: | :--- | :---: | :--- |
| 1 | Hybrid 实机联调 | **PASS** | CentOS 虚拟机 `reconcilex-api` 运行 `AUTH_MODE=hybrid`，本地 HS256 与集团 IAM RS256 双轨实测通过；跨容器 `http://eaop-iam-api:8090` 与 Redis 7 吊销连通 |
| 2 | 用户身份映射 | **PASS** | 采用 `(tenant_id, user_id)` 精准同步主业务租户 `prod_v11_1797759816`（4 账号），回填 `iam_tenant_id`/`iam_user_id`；重名邮箱 `prod_v11_1797759146` 触发 Fail-Closed 阻断 |
| 3 | UUID 和密码哈希一致性 | **PASS** | 全部 4 个历史租户与 16 个有效 Argon2id 账号基线指纹校验 `BASELINE_16_USERS_MISSING_OR_ALTERED=0`；已同步用户零改密即可使用原密码登录 IAM |
| 4 | 租户隔离 | **PASS** | PG16 `FORCE RLS`（IAM 11 表 + ReconcileX 29 表）实库验证通过；集团总部默认只读监管，写操作 `403`；子公司访问 `/tenants/subsidiaries` 与 `/switch-tenant` 均返回 `403` |
| 5 | RS256 和 JWKS | **PASS** | `/.well-known/jwks.json` 正常发布 RS256 公钥（`kid: iam-k-20261222-61d33e23`）；ReconcileX Hybrid 通过 `shared/iam_sdk` 零信任验签通过；管理台展示实时 JWKS |
| 6 | Refresh Token 安全 | **PASS** | 单次轮换、旧 Refresh Token 重放触发 `TOKEN_REUSE_ALERT` 全族熔断、登出后 Redis 7 即时吊销（同步失效于 IAM 与 ReconcileX）；前端 `client.ts` 单飞刷新锁防竞态 |
| 7 | 人员审批 | **PASS** | `PROMOTE_TO_HQ`、`DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY`、`TRANSFER_BETWEEN_SUBSIDIARIES`、`ROLE_CHANGE_REQUEST` 全流程实测通过；SoD 禁止自批（`409`）；降职原子撤销集团权并递增 `token_version` |
| 8 | 回滚验证 | **PASS** | 虚拟机实机完成 `hybrid -> local` 回滚演练（保留 0005 字段与映射，零数据库 downgrade），原有 HS256 与业务全部正常后再次切回并长期保持 `AUTH_MODE=hybrid` |
| 9 | 管理控制台功能 | **PASS** | `apps/iam-admin/` 完整实现 10 大企业级模块 + 登录页；浏览器实机逐页验收全部通过，复测 43 请求 `0` 个 HTTP ≥ 400 与 `0` 个 Console Error |
| 10 | 前端测试 | **PASS** | `vue-tsc --noEmit` 0 错误；`vite build` 生产构建 `✓ built in 6.44s`；真实浏览器 10 模块 + 总部只读监管切换 + 子公司隔离 E2E 通过 |
| 11 | 后端测试 | **PASS** | `platform/iam` 本地 `13 passed` + 虚拟机实库 PG16/Redis7 `2 passed`（合计 `15/15`）；`apps/reconcilex/backend` 本地回归 `73 passed, 6 skipped` |
| 12 | Docker 部署 | **PASS** | 13 个目标容器全部健康运行（`eaop-iam-admin` `8091`、`eaop-iam-api` `127.0.0.1:8090`、`eaop-iam-postgres` `127.0.0.1:5433`、`eaop-iam-redis` `127.0.0.1:6380` + ReconcileX 9 容器）；零新建 DB/Redis 卷 |
| 13 | 安全审计 | **PASS** | `iam_audit_logs`/`iam_login_logs` PG16 Append-Only 防改删通过；Nginx 封锁 `/iam-api/metrics` 与 `/iam-api/api/v1/internal/` 返回 `403`；全仓密钥扫描 0 泄露 |
| 14 | GitHub 提交记录 | **PASS** | 严格遵守 `feature/iam-hybrid-verification` & `feature/iam-admin-console` -> `develop` -> `main` 合并规范，无 `--force` 与 `reset --hard` |
| 15 | 遗留问题 | **PASS**（已如实登记） | 见第十五节，所有非阻断项与生产上线前置条件均已透明列出 |

---

## 二、分项实测证据详情

### 1. Hybrid 实机联调（`PASS`）
- **前置全量一致性备份**：执行于切换前，保存于虚拟机隔离路径 `~/backups/phase25_pre_hybrid_20261222_150200/`（目录权限 `700`，`.env` 备份权限 `600`，未入库 Git）：
  - `reconcilex_pg16.sql`（`484K`，SHA256 `8167ce8d...`，结构与数据完整可读）
  - `eaop_iam_pg16.sql`（`89K`，SHA256 `695cf252...`，结构与数据完整可读）
  - `reconcilex_users_baseline_fingerprint.txt`（16 条有效账号基线指纹，SHA256 `5e767914...`）
- **最小侵入容器拓扑**：通过 [`apps/reconcilex/docker-compose.iam-hybrid.yml`](../../apps/reconcilex/docker-compose.iam-hybrid.yml) 与 [`apps/reconcilex/backend/Dockerfile.hybrid`](../../apps/reconcilex/backend/Dockerfile.hybrid) 仅将 `reconcilex-api` 接入 `eaop_iam_net` 并打包 `shared/iam_sdk`，其余 8 个 ReconcileX 容器（PG16/Redis7/4 Workers/Beat/Nginx）未改动。
- **Alembic `0005` 增量迁移**：在 `AUTH_MODE=local` 下由 `0004_v121_ops_idx_archive` 升级至 `0005_add_iam_identity_mapping`，29 张表 `FORCE RLS` 保持完整有效。
- **双轨实测结果**：
  - 未同步的历史租户与已同步租户均能正常使用 ReconcileX 原有 HS256 认证；
  - 已同步租户 `prod_v11_1797759816` 账号可通过 EAOP IAM 签发 RS256 令牌直接调用 ReconcileX 业务接口，权限码自动映射正确。

### 2. 用户身份映射（`PASS`）
- [`platform/iam/app/cli/sync_reconcilex.py`](../../platform/iam/app/cli/sync_reconcilex.py) 强制要求 `--tenant-code`，以 `(tenant_id, user_id)` 唯一标识源用户，并执行 `--backfill-reconcilex-mapping` 回填。
- 在 EAOP IAM 中建立标准三级组织结构：`platform` (`PLATFORM`) → `group_hq` (`GROUP_HQ`) → `prod_v11_1797759816`（主业务子公司，4 账号精准同步）与 `sub_iso_test`（独立隔离测试子公司）。
- 针对与 `prod_v11_1797759816` 存在重名邮箱的历史测试租户 `prod_v11_1797759146`，实测同步命令触发 Fail-Closed 拦截（`DUPLICATE_EMAIL_FAIL_CLOSED=PASS`），严禁跨租户邮箱合并。

### 3. UUID 和密码哈希一致性（`PASS`）
- 切换前、迁移后、回滚后及最终切回 `AUTH_MODE=hybrid` 后，全量比对 ReconcileX `users` 表 16 条有效 Argon2id 账号基线：
  - `USERS_UUID_AND_ARGON2_IMMUTABLE=True`
  - `BASELINE_16_USERS_MISSING_OR_ALTERED=0`
- `prod_v11_1797759816` 4 名用户（`admin/op/l1/l2@prod-v11.com`）的 UUIDv7 与 Argon2id 密码哈希一字未改，原密码零重置直接登录 IAM 成功。

### 4. 租户隔离（`PASS`）
- **数据库层**：虚拟机实库运行 `test_pg16_live_rls_iam.py` 通过（`2 passed in 0.70s`），验证 `eaop_iam_app` 非超管账号 `NOBYPASSRLS` 下 11 张租户表零串读；同时修复并实测验证了单事务跨租户切换上下文自动 `session.flush()`（[`platform/iam/app/core/rls.py`](../../platform/iam/app/core/rls.py)）。
- **API 与代理层**：
  - 集团总部切换进入 `prod_v11_1797759816` 只读监管视角后，查询用户成功（`sub_users=5`），尝试创建组织写接口返回 `403`；
  - 子公司 `sub_iso_test` 管理员访问 `GET /api/v1/tenants/subsidiaries` 返回 `403`，尝试 `POST /api/v1/auth/switch-tenant` 切换至 `prod_v11_1797759816` 返回 `403`。
- **浏览器 UI 层**：`sub_iso_test` 登录后左侧隐藏「子公司管理」、顶部无租户切换器、直接访问 `/subsidiaries` 被守卫重定向至 `/dashboard`。

### 5. RS256 和 JWKS（`PASS`）
- `GET http://127.0.0.1:8091/iam-api/.well-known/jwks.json` 返回 `200`，展示激活公钥 `kid: iam-k-20261222-61d33e23`（`alg: RS256`, `kty: RSA`）。
- `reconcilex-api` 容器内部加载 `shared/iam_sdk` 成功（`SDK_IMPORTED=True`, `INTERNAL_JWKS_KEYS=1`），无共享私钥验签正常。

### 6. Refresh Token 安全（`PASS`）
- 虚拟机实机及自动化测试均验证：Refresh Token 一次性轮换成功；重放已使用旧 Refresh Token 立即触发 `TOKEN_REUSE_ALERT` 并熔断整个 `token_family_id`；登出与改密即时写入 Redis 7 吊销键并同步失效于 ReconcileX Hybrid 接口。
- 前端 [`apps/iam-admin/src/api/client.ts`](../../apps/iam-admin/src/api/client.ts) 实现 Single-Flight 单飞刷新锁，杜绝并发 401 误触发重放熔断。

### 7. 人员审批（`PASS`）
- 四类变更全部实测闭环：
  1. `PROMOTE_TO_HQ`（子公司升职调入集团总部）
  2. `DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY`（集团降职/空降至子公司）
  3. `TRANSFER_BETWEEN_SUBSIDIARIES`（跨子公司平调）
  4. `ROLE_CHANGE_REQUEST`（高敏角色变更）
- 实测确认：申请人尝试自批被后端强制拦截返回 `409 Conflict`（SoD）；降职/空降至子公司审批通过后，后端原子事务撤销集团成员身份、集团角色与总部切换权，并递增 `token_version` 吊销旧集团令牌。

### 8. 回滚验证（`PASS`）
- 虚拟机实机执行 `hybrid -> local` 回滚演练：仅修改 `AUTH_MODE=local` 并重建 `reconcilex-api` + `nginx -s reload`，保留 0005 字段与映射；实测原用户 HS256 登录、业务 API 与 29 表 RLS 正常（`M2_6_ROLLBACK_TO_LOCAL=PASS`）。
- 回滚验证完成后正式切回 `AUTH_MODE=hybrid`，最终状态确认：`RECONCILEX_AUTH_MODE=hybrid`、`M2_6_FINAL_HYBRID_CUTOVER=PASS`。

### 9. 管理控制台功能（`PASS`）
[`apps/iam-admin/`](../../apps/iam-admin/) 完成全部 10 大功能模块与登录页，并全部接入真实 `platform/iam` API（零伪造统计）：
1. 集团运营总览（`/dashboard`）— 实测展示 `group_hq` 组织 `1`、子公司 `2`、用户 `3/3`、待审批 `1`、登录失败 `1`
2. 组织架构管理（`/organizations`）— 多级树、编辑、归档与子树成员
3. 子公司管理（`/subsidiaries`）— 实测展示 `prod_v11_1797759816`（5/5 人，1 组织，0 待审）与 `sub_iso_test`（4/4 人，1 组织，1 待审）及一键「进入只读监管」
4. 用户管理（`/users`）— 搜索、新建、角色/组织绑定、重置密码、强踢下线，详情抽屉零敏感凭据暴露
5. 角色管理（`/roles`）— 10 个 RBAC 角色授权与 4 条静态 SoD 互斥规则维护
6. 权限管理（`/permissions`）— 33 项 `<app_code>:<resource>:<action>` 分组权限树与 14 项高敏标识
7. 人员变更审批工作台（`/personnel-changes`）— 四类变更发起、SoD 自批拦截标识、审批决策与 `execution_summary` 回执抽屉
8. 登录审计（`/login-audit`）— 只读登录事件分页检索与真实异常 KPI
9. 安全审计（`/security-audit`）— 只读审计列表与 `before_state`/`after_state` 变更快照抽屉
10. 系统配置与个人安全（`/settings`）— 租户安全策略、实时 JWKS 公钥查看/轮换、应用注册表、本人在线会话与修改密码

### 10. 前端测试（`PASS`）
- **TypeScript 严格检查**：`npm run typecheck`（`vue-tsc --noEmit`）退出码 `0`，零类型错误。
- **生产构建**：`npm run build`（本地与 Docker `node:22-alpine` 镜像内均通过，`✓ 1719 modules transformed.`）。
- **实机浏览器 E2E**：
  - 首轮全量遍历 10 页面 + 总部只读监管 + 子公司隔离，发现 1 处切视角/登出瞬间 `<router-view :key>` 重挂载触发的瞬态 403/401 竞态；
  - 已立即根因修复（`v-if="auth.isAuthenticated && auth.profile"` + `SubsidiariesView` 权限守卫），热更新容器后复测 43 个网络请求达到 **`HTTP >= 400: 0`**、**`Console Errors: 0`**。

### 11. 后端测试（`PASS`）
- `platform/iam` 本地 pytest：`13 passed, 2 skipped`（跳过的 2 项为需实库环境变量的 PG16/Redis7 用例）。
- `platform/iam` 虚拟机实库 PG16 + Redis 7 pytest：`tests/test_pg16_live_rls_iam.py` **`2 passed in 0.70s`**（`FORCE RLS` + Append-Only 触发器 + Redis 7 共享吊销全通过）。
- `apps/reconcilex/backend` 本地回归：`73 passed, 6 skipped in 27.93s`（包含 `test_iam_hybrid_integration.py` 双轨集成测试）。

### 12. Docker 部署（`PASS`）
- 虚拟机最终运行容器清单（全部稳定健康）：
  - `eaop-iam-admin`：`0.0.0.0:8091 -> 80/tcp`（`healthy`，独立项目，无新数据卷）
  - `eaop-iam-api`：`127.0.0.1:8090 -> 8090/tcp`（`healthy`）
  - `eaop-iam-postgres`：`127.0.0.1:5433 -> 5432/tcp`（`healthy`，复用 `eaop_iam_pg_data`）
  - `eaop-iam-redis`：`127.0.0.1:6380 -> 6379/tcp`（`healthy`，复用 `eaop_iam_redis_data`）
  - ReconcileX 9 个常驻容器（`reconcilex-api`/`nginx`/`postgres`/`redis`/`beat`/4 workers）全部健康运行，原有 6 个数据卷零重建。

### 13. 安全审计（`PASS`）
- 网关隔离：`GET /healthz` (`200`)、`GET /` (`200`)、`GET /iam-api/.well-known/jwks.json` (`200`)、`GET /iam-api/metrics` (**`403`**)、`GET /iam-api/api/v1/internal/authorize` (**`403`**)。
- 内部端口零公网暴露：`8090`、`5433`、`6380`、`5432`、`6379` 严格绑定 `127.0.0.1`。
- 备份与源码隔离：原始备份 `E:\ReconcileX` 全程零触碰；数据库转储与测试凭据仅保存在虚拟机 `chmod 600/700` 目录，未进入 Git 仓库。

### 14. GitHub 提交记录（`PASS`）
- 分支流严格遵循：`feature/iam-hybrid-verification`（`010ff87`）→ `develop`（`423bba3`）→ `feature/iam-admin-console` → `develop` → `main`（无 `--force`、无 `reset --hard`）。
- `.github/workflows/ci-iam.yml` 已同步补齐 `iam-admin-console-build` CI 流水线任务。

### 15. 遗留问题与后续优化建议
1. **生产级 TLS/HTTPS 终结（非开发/测试阻断，但属生产上线必选项）**：当前虚拟机通过内网 HTTP `8091` / `8088` 访问；正式生产环境需在集团边缘网关/LB 配置 TLS 1.2+/1.3 证书与 HSTS，并限制管理控制台仅集团内网或零信任 VPN 访问。
2. **历史测试租户清理策略**：ReconcileX 虚拟机中仍按要求完整保留 3 个历史 E2E 租户（未合并、未删除），后续正式生产部署应基于全新初始化库，不携带历史 E2E 测试数据。
3. **前端大包分块优化（P3）**：Vite 提示 Element Plus 主 chunk 超过 500 KB（gzip 后 419 KB），后续可通过 `manualChunks` 拆分 `element-plus` 与 `icons` 提升首屏加载性能；以及浏览器 tab 切换 `ResizeObserver` 良性提示可在 Element Plus 表格容器增加防抖优化。
4. **集中监控与告警（Phase 3 规划）**：`eaop-iam-api` 已暴露内网 `/metrics`，待 Phase 3 接入集团 Prometheus + Grafana + Alertmanager 统一面板。

---

## 三、最终 17 项核心验收问题明确答复

| # | 验收问题 | 明确结论 | 实际核验证据 |
| :---: | :--- | :---: | :--- |
| 1 | ReconcileX 是否已经真正启用 `AUTH_MODE=hybrid`？ | **是（PASS）** | `docker exec reconcilex-api printenv AUTH_MODE` 输出 `hybrid`，回滚演练后已正式切回并持续运行于 `hybrid` |
| 2 | 原有 16 个用户的 UUID 是否保持不变？ | **是（PASS）** | 16 条有效账号基线比对 `BASELINE_16_USERS_MISSING_OR_ALTERED=0`，`uuid_preserved=true` |
| 3 | 原有 Argon2id 密码哈希是否保持不变？ | **是（PASS）** | 基线比对 0 变更；`prod_v11_1797759816` 账号无需改密直接使用原密码登录 IAM 获取 RS256 令牌成功 |
| 4 | 重名邮箱是否实现租户隔离？ | **是（PASS）** | 同步采用 `(tenant_id, user_id)` + `--tenant-code`；针对重名邮箱租户 `prod_v11_1797759146` 实测 Fail-Closed 阻断 |
| 5 | IAM RS256 是否正常？ | **是（PASS）** | IAM 签发 RS256 Access Token，ReconcileX Hybrid 与 IAM 管理台均实机验签通过 |
| 6 | JWKS 是否正常？ | **是（PASS）** | `/.well-known/jwks.json` 通过直连与 Nginx 代理均返回 `200`，公开当前活跃 RS256 公钥 `kid: iam-k-20261222-61d33e23` |
| 7 | Refresh Token 轮换与重放熔断是否正常？ | **是（PASS）** | 实机验证一次性轮换、旧令牌重放触发 `TOKEN_REUSE_ALERT` 全族熔断，且吊销状态经 Redis 7 同步拦截 ReconcileX |
| 8 | 集团总部是否能够按照权限监管子公司？ | **是（PASS）** | `hq_admin@eaop.internal` 实测查看下属 2 家子公司真实统计并无感切换进入 `prod_v11_1797759816` 只读监管视图（写操作返回 `403`） |
| 9 | 子公司之间是否实现零越权？ | **是（PASS）** | `sub_iso_test` 调 `/tenants/subsidiaries` 与 `/switch-tenant` 均返回 `403`；PG16 `FORCE RLS` 实库 2/2 通过；UI 隐藏菜单与路由重定向 |
| 10 | 人员变更审批是否正常？ | **是（PASS）** | 四类人员变更全部实测通过，管理控制台工作台展示完整申请单与 `execution_summary`，SoD 自批拦截 `409` 生效 |
| 11 | 降职后集团权限是否撤销？ | **是（PASS）** | `DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY` 审批事务实测撤销集团成员与集团角色、剥夺总部切换权并递增 `token_version` 吊销旧令牌 |
| 12 | 管理控制台是否能够正常使用？ | **是（PASS）** | `http://<VM>:8091` 全部 10 模块实机浏览器加载真实数据正常，修复瞬态竞态后复测 43 请求 `0` 报错 |
| 13 | Docker 是否正常运行？ | **是（PASS）** | 13 个目标容器全部 `Up` / `healthy`，端口隔离与数据卷保护 100% 合规 |
| 14 | 是否通过完整自动化测试？ | **是（PASS）** | `platform/iam` 13 本地 + 2 实库 PG16/Redis7 全部通过；ReconcileX 73 通过；前端 `vue-tsc` + `vite build` 0 错误 |
| 15 | GitHub 是否安全同步？ | **是（PASS）** | 全仓零密钥/零 `.env`/零备份文件，规范分支合并至 `develop` 与 `main` 并安全推送 `origin`（无 `--force`） |
| 16 | **是否达到测试环境部署标准？** | **已达到（PASS）** | 全栈容器健康、实库 PG16 RLS/Redis 7、Hybrid 双轨与 10 模块管理控制台 E2E 全部验证通过，可直接用于集团集成测试与 UAT 验收 |
| 17 | **是否达到生产环境部署标准？** | **尚未直接达到（需补齐运维前置项）** | 核心身份认证、权限与数据隔离代码已达生产级架构设计标准，但当前 CentOS 虚拟机部署为内网 HTTP 测试态，正式生产上线前必须补齐：**① 边缘 HTTPS/TLS 证书与 HSTS；② 管理台内网零信任访问控制/WAF；③ 独立生产库初始化（不含历史 E2E 租户）与异地定期备份演练；④ 集中监控告警接入** |
