# EAOP IAM 管理控制台独立部署指南（`apps/iam-admin`）

> **文档状态**：已实现并通过 CentOS 虚拟机实机独立容器部署验收（容器名 `eaop-iam-admin`，端口 `8091`）。

---

## 1. 部署拓扑与隔离红线

`apps/iam-admin` 采用 **独立 Docker Compose 项目** 与 **独立前端 Nginx 容器** 部署，严格遵守以下运维红线：

1. **零重复创建数据库与 Redis**：完全复用已运行的 `eaop-iam-api`、`eaop-iam-postgres`、`eaop-iam-redis` 与外部 Docker 网络 `eaop_iam_net`；**绝不新建**任何 PostgreSQL 或 Redis 数据卷。
2. **零触碰 ReconcileX 容器**：独立运行于 `eaop-iam-admin` 项目，不修改 ReconcileX 原有 9 个常驻容器（`reconcilex-*`）及其端口（`8088`）、网络与数据卷。
3. **内网最小暴露**：
   - `eaop-iam-api`（`127.0.0.1:8090`）、`eaop-iam-postgres`（`127.0.0.1:5433`）、`eaop-iam-redis`（`127.0.0.1:6380`）均保持 `127.0.0.1` 仅本机/内网访问；
   - `eaop-iam-admin` 对外仅暴露单一 Web 端口（默认 `8091:80`），所有后端 API 调用通过 Nginx 同源反向代理 `/iam-api/` 转发至内部 `http://eaop-iam-api:8090/`；
   - Nginx 显式封锁 `/iam-api/metrics` 和 `/iam-api/api/v1/internal/`，外网请求直接返回 `403 Forbidden`。

---

## 2. 端口与容器资源规划

| 组件 | 容器名 | 网络 | 宿主机端口绑定 | 数据卷 |
| :--- | :--- | :--- | :--- | :--- |
| IAM 管理控制台 | `eaop-iam-admin` | `eaop_iam_net`（external） | `0.0.0.0:8091 -> 80/tcp` | 无（无状态静态镜像） |
| IAM 后端 API（复用） | `eaop-iam-api` | `eaop_iam_net` | `127.0.0.1:8090 -> 8090/tcp` | 无 |
| IAM PostgreSQL 16（复用） | `eaop-iam-postgres` | `eaop_iam_net` | `127.0.0.1:5433 -> 5432/tcp` | `eaop_iam_pg_data`（已有） |
| IAM Redis 7（复用） | `eaop-iam-redis` | `eaop_iam_net` | `127.0.0.1:6380 -> 6379/tcp` | `eaop_iam_redis_data`（已有） |

---

## 3. 部署步骤

### 前置检查
1. 确认 `eaop_iam_net` 与 `eaop-iam-api` 均处于 `healthy` 状态：
   ```bash
   docker ps --filter name=eaop-iam
   curl -sf http://127.0.0.1:8090/health/ready
   ```
2. 确认目标端口（默认 `8091`）未被占用：
   ```bash
   ss -tlnp | grep :8091 || true
   ```

### 构建与启动
```bash
cd apps/iam-admin
docker compose config -q
docker compose up -d --build
```

### 部署后探活与安全校验
```bash
# 1. 容器健康检查
curl -sf http://127.0.0.1:8091/healthz

# 2. SPA 首页与 RS256 JWKS 代理均返回 200
curl -s -o /dev/null -w "SPA=%{http_code}\n" http://127.0.0.1:8091/
curl -s -o /dev/null -w "JWKS=%{http_code}\n" http://127.0.0.1:8091/iam-api/.well-known/jwks.json

# 3. 敏感指标与内部服务接口必须返回 403
curl -s -o /dev/null -w "METRICS=%{http_code}\n" http://127.0.0.1:8091/iam-api/metrics
curl -s -o /dev/null -w "INTERNAL=%{http_code}\n" http://127.0.0.1:8091/iam-api/api/v1/internal/authorize
```

---

## 4. 生产环境升级建议（当前未启用项）

当前虚拟机实机验证已达到 **测试环境部署标准**。若要进入公网/集团生产环境，部署层还需补齐：
1. 在集团统一边缘网关或负载均衡层终结 **TLS/HTTPS（TLS 1.2+/1.3）** 并启用 HSTS；
2. 配置集团内网防火墙 / 零信任访问白名单，仅允许运维与集团内网网段访问管理控制台；
3. 接入集中日志（ELK/Loki）与告警（Prometheus + Alertmanager，通过内网 scrape `127.0.0.1:8090/metrics`）。
