# EAOP 部署与运维架构（Deployment Architecture）

> 本文档说明 EAOP 当前已落地子系统 **ReconcileX** 的生产级容器部署架构，以及未来集团级多应用部署与可观测演进规划。

---

## 1. ReconcileX 当前生产容器拓扑（已实现）

ReconcileX 位于 `apps/reconcilex/`，通过独立编排文件 `apps/reconcilex/docker-compose.yml` 管理 **9 个常驻服务 + 2 个一次性初始化/构建任务**，使用独立网络与独立命名数据卷，与宿主机其他项目完全隔离：

```mermaid
flowchart TB
    CLIENT["企业用户浏览器 / 外部 Webhook 推送"] -->|"HTTP :8088<br/>(/metrics 返回 403)"| NGX["reconcilex-nginx<br/>nginx:1.27-alpine"]

    subgraph NET_BE["独立隔离网络 reconcilex_backend_net"]
        NGX --> API["reconcilex-api<br/>FastAPI + Uvicorn (2 Workers)<br/>内网 :8000/metrics"]
        API --> PG["reconcilex-postgres<br/>PostgreSQL 16 (127.0.0.1:5432)"]
        API --> RD["reconcilex-redis<br/>Redis 7 AOF (127.0.0.1:6379)"]

        RD --> W1["worker-ingest (q_ingest, c=4)"]
        RD --> W2["worker-reconcile (q_reconcile, c=2, 4G)"]
        RD --> W3["worker-ai (q_ai_analysis, c=4)"]
        RD --> W4["worker-reverify (q_reverify, c=4)"]
        BEAT["reconcilex-celery-beat<br/>4 项周期调度"] --> RD

        W1 & W2 & W3 & W4 --> PG
    end

    INIT1["reconcilex-frontend-builder (一次性)"] -. 产出静态包 .-> NGX
    INIT2["reconcilex-migrate (一次性)"] -. alembic upgrade head .-> PG
```

### 1.1 容器与端口安全策略
- **唯一对外业务入口**：`reconcilex-nginx`（默认映射宿主机 `8088 -> 80`）。
- **数据库与缓存零公网暴露**：`reconcilex-postgres` 仅绑定 `127.0.0.1:5432`，`reconcilex-redis` 仅绑定 `127.0.0.1:6379` 且强制密码认证。
- **独立持久化卷**：`reconcilex_pg_data`、`reconcilex_redis_data`、`reconcilex_shared_storage`、`reconcilex_cold_archive`、`reconcilex_duckdb_tmp`、`reconcilex_frontend_dist`。
- **严禁危险操作**：生产运维严禁执行 `docker system prune` 或 `docker compose down -v`；涉及 Alembic 数据库结构变更前必须执行 `pg_dump` 备份。

### 1.2 观测与健康探针（已实现）
- 存活探针：`GET /health/live`
- 就绪探针：`GET /health/ready`（实时探测 PostgreSQL 16 与 Redis 7）
- 内部 Prometheus 指标：`http://reconcilex-api:8000/metrics`（多进程汇总目录 `/tmp/rx_prom`，路由模板有界基数保护，输出 HTTP 请求、连接器运行、冷归档节省字节、DB 连接池及 Celery 4 队列深度指标）
- 认证运维观测台：前端 `/cold-archives` 对接 `GET /api/v1/archives/ops-health`，支持实时队列积压、连接池状态、冷归档触发与 DuckDB 一键复核。
- **Flower 状态说明**：当前未部署 Flower 容器（已通过 `/metrics` 与 `/archives/ops-health` 覆盖队列监控），如需独立任务面板可在后续 `infrastructure/monitoring/` 规划中作为内网受控组件引入。

---

## 2. 集团级部署演进规划（未来规划）

| 阶段 | 能力项 | 对应目录 | 状态 |
| :--- | :--- | :--- | :--- |
| Phase 1（当前） | ReconcileX 单机 Docker Compose 独立隔离部署（PG16 + Redis 7 + 4 Celery 队列 + Nginx） | `apps/reconcilex/` | **已实现** |
| Phase 2 | 集团统一边缘网关（HTTPS/TLS 证书自动续期）、Prometheus + Grafana + Alertmanager 集中监控栈、Loki 集中日志与自动化备份脚本 | `infrastructure/*` | **未来规划** |
| Phase 3 | 多应用共享底座容器编排 / Kubernetes（Helm Charts）、PostgreSQL 主从高可用 + 连接池（PgBouncer）、Redis Sentinel/Cluster 与跨区对象存储冷归档 | `infrastructure/*` | **未来规划** |
