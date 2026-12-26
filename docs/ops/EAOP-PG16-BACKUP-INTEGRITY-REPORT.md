# EAOP PostgreSQL 16 备份完整性、安全拦截与脱敏审计报告（C3-03）

> **覆盖阶段**：C3-03-05（完整性与负向破坏测试）、C3-03-06（脱敏与敏感信息扫描审计）、C3-03-07（脚本真实环境兼容性回归与根因修复）
> **执行日期**：2026-12-26（UTC）
> **保护原则**：全部破坏性/负向测试均在独立临时副本目录执行，**严禁修改任何原始备份产物**；事后全部原始备份 `SHA256SUMS` 重新核验 `100% PASS`。

---

## 一、C3-03-05：全量原始备份完整性验证与副本负向破坏测试

### 1.1 正向完整性校验（全部原始备份）

| 备份目录 / 产物 | 权限校验 | `SHA256SUMS` | `PGDMP` 魔数 | 全局角色 SQL | `pg_restore --list` TOC | PG 主版本 | 结果 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `pg16_backup_isolated_20261226T023919Z_100057` (`eaop_iam`) | `700`/`600` | PASS | `PGDMP` | 8 roles, 0 pwd | `172` | `16` | **PASS** |
| `pg16_backup_isolated_20261226T023920Z_100263` (`eaop_ai`) | `700`/`600` | PASS | `PGDMP` | 8 roles, 0 pwd | `157` | `16` | **PASS** |
| `pg16_backup_isolated_20261226T023921Z_100490` (`reconcilex`) | `700`/`600` | PASS | `PGDMP` | 8 roles, 0 pwd | `338` | `16` | **PASS** |
| `pg16_backup_isolated_20261226T023922Z_100714` (`all` × 3 DB) | `700`/`600` | PASS | `PGDMP` × 3 | 8 roles, 0 pwd | `172` / `157` / `338` | `16` | **PASS** |
| `pg16_backup_isolated_20261226T031857Z_34682`（修复后复测 `all`） | `700`/`600` | PASS | `PGDMP` × 3 | 8 roles, 0 pwd | `172` / `157` / `338` | `16`（离线校验） | **PASS** |
| `physical_basebackup_20261226T031000Z` (`tar.gz` + `backup_manifest`) | `700`/`600` | PASS | N/A (物理) | N/A (物理) | `pg_verifybackup` PASS | `16` (`PG_VERSION`) | **PASS** |

### 1.2 副本负向破坏测试（全部仅作用于临时副本）

| 用例编号 | 破坏/异常场景（在副本执行） | 预期退出码 | 实测退出码 | 脚本状态/错误信息 | 原始备份核验 | 结论 |
| --- | --- | ---: | ---: | --- | :---: | :---: |
| `NEG-1` | 翻转 `eaop-c3-pg-src__eaop_ai.dump` 副本偏移量 128 的单字节（`0x2b` → `0xff`） | `20` | **`20`** | `FAILED_SHA256`（`sha256_verified=false`） | 100% 未改动 | **PASS** |
| `NEG-2A` | 删除副本中的 `eaop-c3-pg-src__reconcilex.dump` 后指定 `--source-db reconcilex` | `19` | **`19`** | `Target .dump backup file not found` | 100% 未改动 | **PASS** |
| `NEG-2B` | 缺失 `reconcilex.dump` 时校验同目录 `eaop_iam`，验证 `SHA256SUMS` 整体缺失拦截 | `20` | **`20`** | `SHA256 checksum mismatch detected` | 100% 未改动 | **PASS** |
| `NEG-2C` | 删除副本中的 `SHA256SUMS` 清单文件 | `19` | **`19`** | `SHA256SUMS manifest missing` | 100% 未改动 | **PASS** |
| `NEG-3A` | 将副本 `.dump` 文件权限放宽为 `chmod 644` | `24` | **`24`** | `FAILED_PERMISSIONS` (`Insecure backup file permissions '644'`) | 100% 未改动 | **PASS** |
| `NEG-3B` | 将输出目录权限放宽为 `chmod 755` 并运行 `pg16_backup.sh --dry-run` | `24` | **`24`** | `Insecure backup root permissions '755' (expected 700)` | 100% 未改动 | **PASS** |

---

## 二、C3-03-06：脱敏与敏感信息全量扫描审计

扫描对象（临时解码语料，扫描后立即销毁，原始备份未改动）：三库 `pg_restore -f -` 解码明文 SQL（`eaop_iam` / `eaop_ai` / `reconcilex`）、`globals_eaop-c3-pg-src.sql`、全部 4 份逻辑备份 `backup.log`、`manifest.json`、`baseline_c3_03.json`、`physical_backup_manifest.json` 及全部校验报告 JSON。
完整扫描日志留存位置（虚拟机非 Git）：`/home/reconcilex_ops/eaop-c3-03-archive/verify_reports/c3_03_06_sanitization_scan.txt`（权限 `0600`）。

| 规则编号 | 检查类别 | 正则/字面量匹配规则 | 原始命中数 | 人工复核结果 | 风险结论 |
| --- | --- | --- | ---: | --- | :---: |
| `R01` | 全部邮箱 | `[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}` | 6 | 全部 6 条均为刻意注入的 RFC 2606 合成测试邮箱（`@c3-synthetic.example`：`eaop_iam` 4 条 + `reconcilex` 2 条） | 合规合成数据 |
| `R01B` | 真实/非合成邮箱 | 排除 `@c3-synthetic.example` 后的所有邮箱 | **0** | 零真实用户或生产邮箱 | **CLEAN** |
| `R02` | 中国大陆手机号 | `(^|[^0-9])1[3-9][0-9]{9}([^0-9]|$)` | 4 | 人工逐行核查确认 **4 条全部为误报**：均为 `physical_backup_manifest.json` 中 64 位十六进制 SHA256 摘要内随机连续 11 位数字子串（`eaop_iam`/`eaop_ai`/`reconcilex` SQL 与所有日志中为 **0 命中**） | **CLEAN** |
| `R03` | API Key | `sk-` / `AIza` / `ghp_` / `AKIA` / `xoxb-` / `whsec_` | **0** | 零云/模型/Webhook 密钥泄露 | **CLEAN** |
| `R04` | JWT | `eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}` | **0** | 零 JWT 令牌泄露 | **CLEAN** |
| `R05` | 数据库密码/哈希 | `PASSWORD '` / `SCRAM-SHA-256$` / `$argon2id$` / `$2b$` / `PGPASSWORD=` | **0** | `globals_*.sql` 已生效 `--no-role-passwords`；合成用户使用非敏感占位串；日志零密码记录 | **CLEAN** |
| `R06` | Redis 密码/URI | `redis://:.*@` / `requirepass` / `AUTH ...` | **0** | 零 Redis 凭证泄露 | **CLEAN** |
| `R07` | 私钥 | `BEGIN (RSA\|EC\|DSA\|OPENSSH\|ENCRYPTED)? PRIVATE KEY` | **0** | 零 PEM 私钥泄露 | **CLEAN** |
| `R08` | 内网 IP | RFC 1918（`192.168.*` / `10.*` / `172.16-31.*`） | **0** | 合成审计 IP 统一使用 RFC 5737 `198.51.100.x` TEST-NET-2，零真实内网 IP | **CLEAN** |
| `R09` | Bearer / Token | `Bearer ...` / `access_token` / `refresh_token` | **0** | 零敏感令牌泄露 | **CLEAN** |
| `R10` | 生产实例名/连接串 | 现网容器名或生产回环端口 | **0** | 零生产实例标识与连接串泄露 | **CLEAN** |
| `R11` | 临时超级口令字面量 | `grep -Frl "$C3_PG_SUPERPASS"` 全量语料与备份 | **0** | 零临时口令写入日志或备份 | **CLEAN** |
| `R12` | 临时复制口令字面量 | `grep -Frl "$C3_REPL_PASS"` 全量语料与备份 | **0** | 零复制口令写入日志或备份 | **CLEAN** |

---

## 三、C3-03-07：C3-02 脚本真实环境兼容性回归与根因修复

### 3.1 真实环境发现的两项缺陷与根因修复记录

#### 缺陷 1：`pg16_restore_verify.sh --verify-only` 在无宿主机原生 `pg_restore` 环境执行失败

- **原始失败证据保留**：`/home/reconcilex_ops/eaop-c3-03-archive/verify_reports/c3_03_07_raw_probe_no_host_pg_restore.log`
  - 原始输出：`RC=21` → `ERROR: pg_restore CLI not found and no isolated --target-container provided for TOC listing`
  - 伴生不足：`--verify-only` 报告中 `pg_major_version` 恒为 `"n/a"`，未校验 `.dump` 头部 `Dumped from database version` 主版本兼容性。
- **根因**：CentOS 宿主机仅运行容器化 PostgreSQL 16，未安装宿主机原生 `postgresql` 客户端包；脚本在无 `--target-container` 时缺少离线镜像回退机制，且在 `docker run` 流式读入 stdin 时必须显式传递 `-i`。
- **修复方案（零弱化生产保护）**：
  1. 在 `infrastructure/scripts/pg16_restore_verify.sh` 新增可选参数 `--verify-image <image>`（默认 `postgres:16-bookworm`，白名单正则校验防注入）；当 `--verify-only` 且宿主机无 `pg_restore` 且未指定 `--target-container` 时，调用严格离线容器 `docker run --rm -i --network none --tmpfs /var/lib/postgresql/data --entrypoint pg_restore "$VERIFY_IMAGE" --list < "$DUMP_PATH"`（零网络访问、零匿名卷残留、零数据库连接）。
  2. 从 `pg_restore --list` 输出头提取 `; Dumped from database version: <MAJOR>.<MINOR>`，在 `--verify-only` 模式下真实校验主版本与 `--expected-pg-major` 一致性（不匹配返回 `EXIT=22` `FAILED_VERSION`），并将实际主版本号（`16`）写入 JSON 验证报告。

#### 缺陷 2：`pg16_backup.sh` 的 `manifest.json` 缺少 PostgreSQL 版本与总产物字节数

- **根因**：`pg16_backup.sh` 此前仅在 `backup.log` 记录单文件字节数，未将 `SHOW server_version;` 与总字节数结构化写入 `manifest.json`，不利于自动化审计核对。
- **修复方案**：在 Step 1 就绪检查时采集每实例 `SHOW server_version;`，并在 Step 2/3 累加产物字节数，向 `manifest.json` 增补 `"pg_versions"` 与 `"total_artifact_bytes"` 字段，保持所有既有字段、退出码与生产护栏 100% 向后兼容。

### 3.2 修复后实机 10 项兼容性检查点复测结果

| # | 检查点 | 实机验证内容 | 退出码 | 结果 |
| ---: | --- | --- | :---: | :---: |
| 1 | 参数解析 | `--help`（`0`）、未知参数（`2`）、缺必选参数（`2`） | `0` / `2` | **PASS** |
| 2 | 数据库选择 | 单库×3 / `all`（`0`）、非法库 `postgres` / 注入字符 `bad;db`（`12`） | `0` / `12` | **PASS** |
| 3 | 备份路径 | `..` 路径遍历与 `/etc/eaop` 受保护目录在双脚本均被拦截 | `25` | **PASS** |
| 4 | 文件权限 | 正常 `700`/`600` 通过；`644` 文件与 `755` 目录精准拦截 | `0` / `24` | **PASS** |
| 5 | SHA256 | 全量自校验通过；副本 1 字节翻转精准拦截 | `0` / `20` | **PASS** |
| 6 | PostgreSQL 版本 | `manifest.json` 记录 `16.16`；`--verify-only --expected-pg-major 16` 通过；`--expected-pg-major 15` 拒绝 | `0` / `22` | **PASS** |
| 7 | Docker 容器识别 | 正常识别 `eaop-c3-pg-src`；不存在容器 `eaop-c3-nonexistent` 快速报错 | `0` / `13` | **PASS** |
| 8 | 生产目标硬拦截 | 实机拦截 `eaop-iam-postgres`、`reconcilex-postgres`、缺 `--confirm-production-read`、以及目标库 `eaop_iam`/`eaop_ai`/`reconcilex`（零接触现网容器） | `11` / `23` | **PASS** |
| 9 | 错误退出码与磁盘护栏 | 覆盖 `0/2/10/11/12/13/19/20/21/22/23/24/25`，`--min-free-mb 999999` 返回 `10` | 全一致 | **PASS** |
| 10 | JSON 验证报告 | 修复后离线 `--verify-only` 三库 JSON 报告（`status=VERIFIED_ONLY`, `pg_major_version=16`, `toc_entries=172/157/338`）及 `manifest.json` 合法性 | `0` | **PASS** |

### 3.3 本地自动化回归（修复后全量重跑）

- **Bash 语法检查**（`bash -n`）：`pg16_backup.sh` 退出码 `0`，`pg16_restore_verify.sh` 退出码 `0`。
- **Pytest 自动化套件**（`tests/scripts/test_pg16_backup_restore.py`）：原 35 项全部保留 + 新增 3 项针对上述修复的回归用例（`test_15`、`test_16`、`test_17`）= **`38 passed in 41.63s`**（退出码 `0`，`0 failed`，`0 skipped`）。
