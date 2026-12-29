# EAOP PostgreSQL 16 隔离环境真实备份验证报告（C3-03）

> **阶段定位**：EAOP Phase 3.5 — C3-03（PostgreSQL 16 隔离环境真实备份与完整性验证）
> **执行分支**：`feature/phase35-pg16-reliability`
> **执行日期**：2026-12-26（UTC）
> **安全范围声明**：本报告全部操作仅在独立隔离 PostgreSQL 16 容器 `eaop-c3-pg-src` 内执行；**零连接、零读写、零修改**现网 `eaop-iam-postgres`、`reconcilex-postgres`、`eaop-iam-redis` 及任何现网业务容器。

---

## 一、C3-03-01：隔离 PostgreSQL 16 源环境与资源基线

### 1.1 创建前宿主机磁盘与 Docker 基线

| 核查指标 | 创建前基线 | 约束门槛 | 状态 |
| --- | --- | --- | --- |
| Docker Engine / Compose | `26.1.4` / `v2.27.1` | 复用已有引擎 | PASS |
| 根分区 `/`（`/dev/sda2`） | `35G` 总计 / `24G` 已用 / `9.2G` 可用（`72%`） | C3 容量预算 `<= 400 MB` | PASS |
| 本地镜像缓存 | `postgres:16-bookworm`（`sha256:2124713147eb...`，453 MB）已存在 | 优先复用，零大镜像拉取 | PASS |
| 容器 / 运行数 | `33` 总计 / `23` 运行（16 个 EAOP + 7 个其他项目） | 零触碰现网 | PASS |
| 卷数 / 网络数 | `36` 卷 / `16` 网络 | 严禁 `prune` | PASS |
| 端口 `127.0.0.1:15434` | `PORT_15434_FREE` | 仅回环监听 | PASS |

### 1.2 隔离编排与实例实测属性

隔离编排文件：`infrastructure/compose/docker-compose.c3-pg-test.yml`（`docker compose config --quiet` 校验退出码 `0`）。

| 检查项 | 实测结果 |
| --- | --- |
| Compose Project / 容器名 | `eaop-c3-pg-src` / `eaop-c3-pg-src` |
| Container ID | `ffc9059601a60ab87f093ab29f6f034c917b594aea6ac5f2c6c07e10dd2a0f1e` |
| 镜像与 Image SHA | `postgres:16-bookworm`（`sha256:2124713147eba71a96bc8d4ba2614cb30f5ff42da4326afaaaff0f53cfdd5164`） |
| PostgreSQL 真实版本 | `PostgreSQL 16.16 (Debian 16.16-1.pgdg12+1)`（`server_version_num=160016`，`UTF8`） |
| 关键运行时参数 | `archive_mode=off`、`wal_level=replica`、`max_wal_senders=5` |
| 健康检查状态 | `healthy`（启动后第 6 秒就绪） |
| 隔离网络与 Network ID | `eaop_c3_test_net`（`b46149f643e4f4174d09b91aee699728663c538fdd27ee011164ec05b6ef079a`，仅接入隔离网桥） |
| 隔离数据卷与挂载点 | `eaop_c3_pg_src_data` → `/var/lib/postgresql/data`（零生产目录与 Docker Socket 挂载） |
| 端口映射 | 仅 `127.0.0.1:15434 -> 5432/tcp` |
| 安全加固与日志轮转 | `Privileged=false`、`SecurityOpt=["no-new-privileges:true"]`、`json-file`（`max-size=10m`, `max-file=5`） |
| 资源限额与实测占用 | 限额 `512 MiB` / `1.0 CPU` / `256 PIDs`；实测 `CPU=0.39%`、`Mem=30.37 MiB (5.93%)`、`PIDs=6` |

---

## 二、C3-03-02：三库同构迁移与全合成数据基线

在 `eaop-c3-pg-src` 内使用独立最小权限角色（全部 `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`）与仓库既有缓存镜像执行真实 Alembic 迁移链（通过隔离网络 `eaop_c3_test_net`，**零生产数据复制、零真实用户信息**）：

| 数据库 | 执行镜像与迁移链 | Alembic Revision | 表数 | 合成行数 | 索引数 | 约束数 | FORCE RLS 表/策略 | Append-Only 触发器 | 逻辑库大小 |
| --- | --- | --- | ---: | ---: | ---: | ---: | :---: | ---: | ---: |
| `eaop_iam` | `eaop-iam-iam-api:latest` (`alembic upgrade head`) | `0001_init_eaop_iam` | 18 | 42 | 69 | 56 | 11 / 11 | 2 | 9.01 MiB |
| `eaop_ai` | `eaop-ai-api:phase3-95cfcca` + `eaop-agent-api:phase3-0e98dcb` | `0001_init_model_gateway` + `0002_init_agent_engine` (`alembic_version_agent`) | 19 | 22 | 52 | 37 | 17 / 17 | 4 | 9.00 MiB |
| `reconcilex` | `reconcilex-backend:1.0.0` (`alembic upgrade head`) | `0005_add_iam_identity_mapping` (`0001`→`0005`) | 32 | 30 | 112 | 117 | 29 / 29 | 5 | 10.08 MiB |
| **三库合计** | **与 C3-01 现网结构 100% 同构** | **4 条迁移链全部 HEAD** | **69** | **94** | **233** | **210** | **57 / 57** | **11** | **28.09 MiB** |

- **合成数据业务覆盖**：
  - `eaop_iam`：平台/集团总部/两家子公司 4 个租户、2 个应用、4 名合成用户（`@c3-synthetic.example`）、4 条租户成员关系、3 个角色、4 项权限、3 级组织架构树、1 条子公司升职总部变更审批单（PCR）、2 条不可变登录日志与 2 条审计日志（RFC 5737 `198.51.100.x`）。
  - `eaop_ai`：1 个 Mock Model Provider、1 条脱敏 API Key 与密钥审计、1 个 Model + 价格版本 + 路由策略 + 租户配额、2 条 Append-Only 模型调用日志；1 个 Agent Definition + Version + Tool、1 次 Agent Run、2 个 LangGraph Checkpoint、1 条 Append-Only Tool Call、2 条 Append-Only Run Event、1 条 SoD HITL 审批记录、1 条 Session Memory。
  - `reconcilex`：1 个合成租户（关联 `iam_tenant_id`）、2 个角色、2 名合成操作/审批用户、2 个数据源、2 个字段映射模板、2 个导入批次、4 条 `Decimal(18,4)` 标准化订单/支付流水、1 条规则、1 个对账任务、1 组匹配（2 条明细）、1 条金额差异异常（¥50.0000）、1 条 AI 分析、1 条处置方案、1 条 Append-Only 审批记录、1 条复核记录、2 条 Append-Only 审计日志。
- **备份前数据基线 JSON**：已归档至虚拟机 `/home/reconcilex_ops/eaop-c3-03-archive/baseline_c3_03.json`（权限 `0600`），`SHA256=bfc2c0f484bb2c48f1548fd48986a0780012fb5b5bf7f7e1121422ce8a8714df`。

---

## 三、C3-03-03：真实逻辑备份验证（`pg16_backup.sh`）

使用 `infrastructure/scripts/pg16_backup.sh --mode isolated --instance eaop-c3-pg-src` 依次完成单库与三库全量真实备份（底层真实调用 `pg_dump --format=custom --compress=6` 与 `pg_dumpall --globals-only --no-role-passwords`）：

| 备份场景 | UTC 时间戳 | 数据库 | 产物文件 | 大小（Bytes） | PG 版本 | 耗时 | 退出码 | PGDMP / TOC 条目 | SHA256 |
| --- | --- | --- | --- | ---: | --- | ---: | ---: | --- | --- |
| 1. 单库 IAM | `20261226T023919Z` | `eaop_iam` | `eaop-c3-pg-src__eaop_iam.dump` | 70,786 | `16.16` | `<1s` (`0s`) | `0` | `PGDMP` / `172` | `d3084ad765b9528a5fbbf26a89bcbf7d022e57cb3300266e0666cdbaa8139587` |
| 1b. 单库 IAM 角色 | `20261226T023919Z` | globals | `globals_eaop-c3-pg-src.sql` | 1,474 | `16.16` | `<1s` | `0` | 8 角色 / 0 密码行 | `b54bb91a861d99a49c691bea4aa75ffe2a8cc24b7c691fb77a5bfbed09d1e460` |
| 2. 单库 AI | `20261226T023920Z` | `eaop_ai` | `eaop-c3-pg-src__eaop_ai.dump` | 72,717 | `16.16` | `<1s` (`0s`) | `0` | `PGDMP` / `157` | `526b90b6451f3bb84ade071b7200003cc6160023c078465baf4f34685380c4a6` |
| 2b. 单库 AI 角色 | `20261226T023920Z` | globals | `globals_eaop-c3-pg-src.sql` | 1,474 | `16.16` | `<1s` | `0` | 8 角色 / 0 密码行 | `b838923d096b7e01e8675cf06fc2d073347ba8593df86c2803d84e5c48d1a6b0` |
| 3. 单库 ReconcileX | `20261226T023921Z` | `reconcilex` | `eaop-c3-pg-src__reconcilex.dump` | 150,010 | `16.16` | `<1s` (`0s`) | `0` | `PGDMP` / `338` | `6464e7db05b57a1f27fc1fae021ad5f55adf42ecc947d7223c9e728a1e324a59` |
| 3b. 单库 Recon 角色 | `20261226T023921Z` | globals | `globals_eaop-c3-pg-src.sql` | 1,474 | `16.16` | `<1s` | `0` | 8 角色 / 0 密码行 | `10d75cc3b31af7c6e972f29e2fc9d9b2c839aa54372d81b7f8899d2fa89f6b7f` |
| 4. 三库全量（修复前） | `20261226T023922Z` | `all` | 3 个 `.dump` + `globals` | 294,987 | `16.16` | `1s` | `0` | `172/157/338` | 详见归档 `pg16_backup_isolated_20261226T023922Z_100714/SHA256SUMS` |
| 5. 三库全量（C3-03-07 修复后复测） | `20261226T031857Z` | `all` | 3 个 `.dump` + `globals` | 294,987 | `16.16` | `1s` | `0` | `172/157/338` | `iam=049b4cee...`, `ai=a2f8a713...`, `rec=fb904ac0...`, `globals=048ba9b4...` |

- **权限与可读性**：全部备份目录权限严格 `0700`，全部 `.dump`、`globals_*.sql`、`SHA256SUMS`、`manifest.json`、`backup.log`、`.eaop_managed_backup` 权限严格 `0600`；`sha256sum -c SHA256SUMS` 全部返回 `OK`（确定）。

---

## 四、C3-03-04：真实物理备份验证（`pg_basebackup` + `pg_verifybackup`）

### 4.1 隔离复制账号与网络发现记录

- 隔离复制账号：`c3_backup_repl`（`rolsuper=f, rolcreatedb=f, rolcreaterole=f, rolcanlogin=t, rolreplication=t, rolbypassrls=f`，仅存在于隔离实例 `eaop-c3-pg-src`）。
- **实机运维发现**：`postgres:16-bookworm` 默认 `initdb` 生成的 `pg_hba.conf` 仅放行 `127.0.0.1/32` 与 `::1/128` 的 `replication` 连接，首次从隔离网桥 `eaop_c3_test_net` 发起 `pg_basebackup` 返回退出码 `1`（`FATAL: no pg_hba.conf entry for replication connection ... user "c3_backup_repl"`）。
- **隔离处置**：仅在隔离实例 `eaop-c3-pg-src` 追加最小范围规则 `host replication c3_backup_repl samenet scram-sha-256` 并执行 `SELECT pg_reload_conf();`（免重启生效）；未触碰任何现网 PostgreSQL 配置。

### 4.2 真实物理备份与校验结果

执行命令（通过隔离网络 `eaop_c3_test_net`，并挂载 `--tmpfs /var/lib/postgresql/data` 避免匿名卷泄漏）：

```bash
docker run --rm --network eaop_c3_test_net --tmpfs /var/lib/postgresql/data \
  -u "$(id -u):$(id -g)" -v "${STAGE_DIR}:/backup_out" \
  -e PGPASSWORD="<ephemeral-isolated-repl-pass>" \
  --entrypoint pg_basebackup postgres:16-bookworm \
  -h eaop-c3-pg-src -p 5432 -U c3_backup_repl \
  -D /backup_out/pgdata -Fp -X stream --checkpoint=fast --manifest-checksums=SHA256 --verbose
```

| 指标 | 实测结果 |
| --- | --- |
| `pg_basebackup` 客户端/服务端版本 | `16.16 (Debian 16.16-1.pgdg12+1)` / `16.16`（完全兼容） |
| `pg_basebackup` 退出码 / 耗时 | `0` / `2s` |
| 流式 WAL 范围 | `Timeline 1`，`Start-LSN=0/3000028` → `End-LSN=0/3000100`（包含 `1` 个流式 WAL 段） |
| `PG_VERSION` | `16` |
| 原始展开大小 / 压缩归档大小 | `69,844,160 Bytes`（`67 MiB`） / `6,728,836 Bytes`（`6.4 MiB`） |
| `backup_manifest` | `2,285` 行 SHA256 文件校验清单，`Manifest-Checksum=71a7ff090c4efb5b28cfaf5eb0dd1d59035adc050338346485d6f4b3f9b55552` |
| `pg_verifybackup` 校验结果 | **`backup successfully verified`**（退出码 `0`） |
| 归档位置（虚拟机非 Git） | `/home/reconcilex_ops/eaop-c3-03-archive/physical_basebackup_20261226T031000Z/`（`chmod 700`，产物 `chmod 600`） |
| 归档 SHA256 | `eaop-c3-pg-src_basebackup_20261226T031000Z.tar.gz`: `2d080ddecc90a5eabf460a2a71e12aca979f50d8c8ad0d0a34c2b1e46728d2db`<br>`backup_manifest`: `3fa25ae845c30c010d975b2f570c9ddb2b56c8081190a60984a391c11dc5956c` |
| 源库一致性复核 | `eaop_iam`/`eaop_ai`/`reconcilex` 表数 `18/19/32` 保持不变，`archive_mode=off` 未修改 |

> **关键边界声明（物理基础备份 vs 完整 WAL PITR）**：本次 `pg_basebackup -X stream` 验证的是**崩溃一致的物理全量基础备份点（Base Backup）**，仅包含备份窗口内的流式 WAL（`0/3000028`→`0/3000100`），**不等同于连续 WAL 归档与任意时间点恢复（PITR）**。完整 WAL 归档与 PITR 演练保留在后续 **C3-06**（当前明确标记为 **`NOT TESTED`**），本阶段不宣称已实现 PITR。

---

## 五、归档留存与 C3-04 移交清单

所有 C3-03 校验通过的逻辑/物理备份与基线 JSON 已留存于虚拟机受控测试归档目录 `/home/reconcilex_ops/eaop-c3-03-archive/`（权限 `0700`，总占用 **`8.0 MB`**，仅占 `400 MB` 预算的 `2.0%`，**未提交任何备份文件至 Git**）：

- `baseline_c3_03.json`（备份前三库对象与精确行数基线）
- `logical_backups/`（单库 × 3 + 三库全量 × 1）
- `logical_backups_post_fix/pg16_backup_isolated_20261226T031857Z_34682/`（C3-03-07 修复后复测全量三库备份，建议作为 C3-04 独立目标库恢复演练标准输入）
- `physical_basebackup_20261226T031000Z/`（经 `pg_verifybackup` 校验通过的物理基础备份压缩归档）
- `verify_reports/`（全部 JSON 校验报告、原始缺陷日志与脱敏扫描报告）
