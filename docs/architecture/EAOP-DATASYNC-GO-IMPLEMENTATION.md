# EAOP Go 基础设施 #2 — DataSync 高并发数据同步与 Connector Hub 协议引擎实现规范（`data/datasync/`）

**文档版本**：v1.0（`feature/go-datasync`，基于 `origin/develop@a4462af`）  
**服务标识**：`eaop-datasync-api`（纯 Go 1.23，端口 `8111`）  
**独立逻辑库**：PostgreSQL 16 `eaop_datasync`（`NOBYPASSRLS` 双角色 `eaop_ds_owner` / `eaop_ds_app`，独立 SQL 迁移 `data/datasync/migrations/0001_init_datasync.sql`）  
**Redis 命名空间**：`eaop:datasync:`（Lua 原子分布式锁，默认 Fail-Closed 返回 `503`）

---

## 1. 架构定位与双栈边界

严格对齐 [`EAOP-DATA-PLATFORM-IMPLEMENTATION.md`](EAOP-DATA-PLATFORM-IMPLEMENTATION.md)、[`EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md`](EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md) 与 [`EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`](EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md)：

- **与 Python `data/` 控制面协同零冲突**：`data/datasync/` 承担高并发流式数据同步与多协议连接器数据面执行职责（端口 `8111`），独立于 `data/`（FastAPI 控制面，端口 `8093`），严禁修改既有 `data/{integration,governance,quality,lineage,metadata,app,migrations,tests}/`、`platform/`、`apps/`、`ai/`、`shared/`、`infrastructure/`。
- **零反向依赖**：不引用或直连任何业务应用库，仅通过标准 `/.well-known/jwks.json` 兼容 `platform/iam` RS256 零信任鉴权体系。

---

## 2. 目录结构与核心模块

```text
data/datasync/
├── cmd/eaop-datasync-api/main.go        # 服务入口、优雅启停、PG16/Redis7 初始化（:8111）
├── migrations/0001_init_datasync.sql    # 独立逻辑库 eaop_datasync 迁移（FORCE RLS + HQ只读 + Append-Only）
├── internal/
│   ├── config/config.go                 # 环境变量配置与安全基线校验（前缀/Fail-Closed）
│   ├── model/models.go                  # 领域模型与任意精度 ExactDecimal（严禁 float64）
│   ├── security/
│   │   ├── ssrf.go                      # Go SSRF 阻断器（DNS+私网/回环/169.254/IPv6映射+禁重定向）
│   │   ├── crypto.go                    # AES-256-GCM 凭证加密与历史密钥轮换解密
│   │   └── redact.go                    # 出站日志/URL/Bearer Token 敏感脱敏
│   ├── auth/iam.go                      # 纯 Go 标准库 RS256 JWKS 本地验签、X-Tenant-Id 防伪造、HQ 只读
│   ├── connector/                       # Connector Hub 统一协议适配层
│   │   ├── connector.go                 # Adapter 抽象与协议注册表
│   │   ├── http_rest.go                 # HTTP/REST 流式连接器（SSRF + 禁重定向 + 禁环境代理）
│   │   ├── sftp.go                      # SFTP 连接器（SHA-256 Host Key 指纹固定，非 dev 缺失返回 422）
│   │   ├── webhook_stream.go            # Webhook/Stream 流式 NDJSON 连接器
│   │   └── mock.go                      # 确定性流式 Mock 适配器（含高精度十进制与断点游标）
│   ├── engine/pipeline.go               # 有界并发 Pipeline + 背压通道 + 流式字节上限(413) + 精确十进制
│   ├── lock/redis_lock.go               # Redis 7 eaop:datasync: Lua 原子分布式锁 + Fail-Closed(503)
│   ├── store/                           # 存储抽象、PG16 pgxpool FORCE RLS 短事务实现与内存测试桩
│   ├── metrics/metrics.go               # Prometheus /metrics 原子指标导出
│   └── api/handler.go                   # /api/v1/datasync/* REST API 与 /health/live、/health/ready
├── Dockerfile                           # 多阶段 Go 1.23 非 root 镜像（UID 10001）
└── go.mod                               # Go 1.23 模块声明
```

---

## 3. 核心安全与高并发红线设计

1. **Connector Hub 协议安全**：
   - **SSRF 阻断**：`SSRFGuard` 解析目标 DNS 并在 `DialContext` 阶段对每个解析 IP（含 `Addr.Unmap()` 还原 `::ffff:127.0.0.1` / `::ffff:169.254.169.254` 等 IPv6 映射地址）阻断私网/回环/链路本地/元数据/组播网段；`http.Client` 强制 `CheckRedirect -> http.ErrUseLastResponse` 且 `Proxy: nil`。
   - **SFTP Host Key 指纹固定**：非 `dev` 环境未提供或格式非法（非 `SHA256:<base64-32B>`）直接返回 `422 DATASYNC_SFTP_HOST_KEY_PIN_REQUIRED`；握手阶段通过 `ssh.FingerprintSHA256` 与 `subtle.ConstantTimeCompare` 校验防 MITM。
   - **凭证加密与日志脱敏**：凭证以 AES-256-GCM（`v1:<base64>`）密文入库，响应 JSON 永不返回明文；支持多密钥轮换解密；所有错误与审计日志经 `RedactString`/`RedactMap` 脱敏。
2. **高并发流式同步引擎与高精度红线**：
   - **有界并发 + 背压**：生产者逐行流式读取（单行读取绑定剩余字节上限，防止超大单行 OOM），通过有界通道 `make(chan BatchWorkItem, channelBufferSize)` 派发给有界 Worker Pool（`maxConcurrency`），全程绑定 `context.WithTimeout`。
   - **流式字节上限（`413`）**：累计字节超过 `max_payload_bytes` 立即中断流并返回 `HTTP 413`，零整包内存加载。
   - **零 `float64` 精度丢失**：解码使用 `json.Decoder.UseNumber()`，金额与高精度字段通过 `model.ExactDecimal`（基于 `math/big.Int` 定点缩放）全程透传校验与累加。
   - **确定性幂等与断点续传**：强制校验 `Idempotency-Key` + 规范化请求载荷 SHA-256 哈希，同 Key 同载荷幂等重放（`200` + `X-Idempotent-Replay: true`），同 Key 异载荷返回 `409 DATASYNC_IDEMPOTENCY_CONFLICT`；成功提交后推进 `datasync_pipelines.checkpoint_cursor`。
3. **短事务红线与分布式锁**：
   - 每次 PG16 访问均在独立短事务内绑定 `set_config('app.current_tenant_id', ..., true)` 与 `set_config('app.hq_supervisory_scope', ..., true)` 并立即 `Commit()` 释放连接，**外呼外部连接器期间零打开 DB 事务**。
   - 执行同步前申请 `eaop:datasync:lock:pipeline:<tenant>:<pipeline>` 分布式锁，释放使用 Lua `GET == ARGV[1] then DEL` 原子脚本；并发冲突返回 `409`，Redis 异常默认 Fail-Closed 返回 `503`。
4. **PG16 隔离与不可篡改审计（5 张核心表）**：

| 表名 | ENABLE + FORCE RLS | HQ 只读监管 | Append-Only 触发器 |
| --- | :---: | :---: | :---: |
| `datasync_connectors` | YES | SELECT ONLY | - |
| `datasync_pipelines` | YES | SELECT ONLY | - |
| `datasync_sync_runs` | YES | SELECT ONLY | - |
| `datasync_sync_batch_logs` | YES | SELECT ONLY | **YES (`BEFORE UPDATE OR DELETE`)** |
| `datasync_audit_events` | YES | SELECT ONLY | **YES (`BEFORE UPDATE OR DELETE`)** |

---

## 4. API 契约总览（`:8111`）

| 端点 | 方法 | 说明 |
| --- | --- | --- |
| `/health/live` | `GET` | 存活探针（固定 `200`） |
| `/health/ready` | `GET` | 就绪探针（实测 PG16 `SELECT 1` + Redis 7 `PING`，任一异常返回 `503`） |
| `/metrics` | `GET` | Prometheus 文本指标导出 |
| `/api/v1/datasync/connectors` | `POST` / `GET` | 注册（SSRF/SFTP 422 校验、AES-256-GCM 加密）/ 查询连接器 |
| `/api/v1/datasync/connectors/{id}` | `GET` / `DELETE` | 查询 / 删除连接器 |
| `/api/v1/datasync/connectors/{id}/test` | `POST` | 连接器连通性探测（短事务提交后外呼） |
| `/api/v1/datasync/pipelines` | `POST` / `GET` | 创建 / 查询同步管道 |
| `/api/v1/datasync/pipelines/{id}` | `GET` | 查询同步管道及最新 Checkpoint 游标 |
| `/api/v1/datasync/pipelines/{id}/runs` | `POST` | 触发幂等流式同步（`Idempotency-Key`、分布式锁、`413`/`409`/`503`） |
| `/api/v1/datasync/sync-runs` | `POST` / `GET` | 触发 / 查询同步执行记录 |
| `/api/v1/datasync/sync-runs/{id}` | `GET` | 查询同步执行详情与 Append-Only 批次流水 |
| `/api/v1/datasync/audit-events` | `GET` | 查询 Append-Only 审计事件 |
