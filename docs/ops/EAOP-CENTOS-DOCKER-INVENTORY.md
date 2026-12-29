# EAOP CentOS 虚拟机 Docker 全量资产只读盘点清单

**巡检时间**：2026-12-25  
**宿主机环境**：CentOS 7（Linux `3.10.0-1160.el7.x86_64`，主机名 `AI100`，4 vCPU，15 GiB RAM，无 GPU）  
**Docker 引擎**：Server `26.1.4`，`DockerRootDir=/var/lib/docker`（注：专用低权运维账户无 `/var/lib/docker` 底层目录直读权限，所有空间统计均来自官方 Docker API `docker system df -v`、`docker inspect` 及 `df -h`/`lsblk` 实时采集）。

---

## 1. 清理前系统分区与存储总览

### 1.1 系统磁盘分区（`df -h` / `lsblk`）

| 设备 | 容量 | 已用 | 可用 | 使用率 | 挂载点 | 备注 |
|---|---:|---:|---:|---:|---|---|
| `/dev/sda` | `60G` | — | — | — | 整盘 | `sda1(1G)+sda2(35G)+sda3(4G)=40G`，**存在约 `20G` 未分配磁盘空间** |
| `/dev/sda1` | `976M` | `139M` | `770M` | `16%` | `/boot` | 系统引导分区 |
| `/dev/sda2` | `35G` | `31G` | **`2.5G`** | **`93%`** | `/` | 根分区与 Docker Root 所在分区（高水位风险） |
| `/dev/sda3` | `4.0G` | `0B` | `4.0G` | `0%` | `[SWAP]` | 交换分区（位于 `sda2` 之后） |

### 1.2 清理前 Docker 资产总账（`docker system df`）

| 资产类型 | 总数 | 活跃引用数 | 总占用 | 初步可回收 |
|---|---:|---:|---:|---:|
| Images | 75 | 22 | `15.71 GB` | `9.666 GB (61%)` |
| Containers | 30 | 20（运行中） | `247.8 MB` | `87.43 kB` |
| Local Volumes | 36 | 13 | `3.554 GB` | `2.011 GB (56%)` |
| Build Cache | 211 | 0 | `220.1 MB`（另有 `1.261 GB` 被旧悬空镜像共享锁定） | `220.1 MB+` |

---

## 2. 全部 30 个容器三类归属分类表

### 2.1 A 类：EAOP 核心资产（共 16 个容器：13 个常驻运行 + 3 个一次性初始化/构建已正常退出 — **100% 绝对保护**）

| 容器 ID | 容器名称 | 状态 | 重启策略 | Compose 项目与配置路径 | 镜像 | 网络 | 数据卷/关键挂载 |
|---|---|---|---|---|---|---|---|
| `0add17bb9c1d` | `reconcilex-api` | Up (healthy) | `unless-stopped` | `reconcilex` (`/home/reconcilex_ops/reconcilex/docker-compose.yml` + `iam-hybrid.yml`) | `reconcilex-backend:1.0.0` (`7f792666f282`) | `reconcilex_backend_net`, `eaop_iam_net` | `reconcilex_shared_storage`, `reconcilex_cold_archive` |
| `78864d2e65fd` | `reconcilex-postgres` | Up (healthy) | `unless-stopped` | `reconcilex` | `postgres:16-bookworm` (`2124713147eb`) | `reconcilex_backend_net` | `reconcilex_pg_data` (`1.109GB`) |
| `a680e74948d5` | `reconcilex-redis` | Up (healthy) | `unless-stopped` | `reconcilex` | `redis:7-alpine` (`4df5c34dc412`) | `reconcilex_backend_net` | `reconcilex_redis_data` (`44.17MB`) |
| `48c0ebf19b79` | `reconcilex-nginx` | Up | `unless-stopped` | `reconcilex` | `nginx:1.27-alpine` (`6769dc3a703c`) | `reconcilex_backend_net`, `reconcilex_frontend_net` | `reconcilex_frontend_dist` (`496kB`) |
| `e6e30ab7eb0e` | `reconcilex-worker-reconcile` | Up | `unless-stopped` | `reconcilex` | `8be00a1e5918` | `reconcilex_backend_net` | `reconcilex_shared_storage`, `reconcilex_duckdb_tmp` |
| `dcac4e174c60` | `reconcilex-worker-ai` | Up | `unless-stopped` | `reconcilex` | `8be00a1e5918` | `reconcilex_backend_net` | `reconcilex_shared_storage` |
| `e03f7230ba57` | `reconcilex-worker-reverify` | Up | `unless-stopped` | `reconcilex` | `8be00a1e5918` | `reconcilex_backend_net` | `reconcilex_shared_storage`, `reconcilex_cold_archive` |
| `ea171e68b6d8` | `reconcilex-worker-ingest` | Up | `unless-stopped` | `reconcilex` | `8be00a1e5918` | `reconcilex_backend_net` | `reconcilex_shared_storage` |
| `4c5fd37c8c17` | `reconcilex-celery-beat` | Up | `unless-stopped` | `reconcilex` | `8be00a1e5918` | `reconcilex_backend_net` | — |
| `ce0762148d52` | `eaop-iam-api` | Up (healthy) | `unless-stopped` | `eaop-iam` (`/home/reconcilex_ops/eaop-iam/docker-compose.yml`) | `eaop-iam-iam-api` (`4719afa11bac`) | `eaop_iam_net` | — |
| `3c52f42d1031` | `eaop-iam-postgres` | Up (healthy) | `unless-stopped` | `eaop-iam` | `postgres:16-bookworm` (`2124713147eb`) | `eaop_iam_net` | `eaop_iam_pg_data` (`50.49MB`) |
| `557b344b8d28` | `eaop-iam-redis` | Up (healthy) | `unless-stopped` | `eaop-iam` | `redis:7-alpine` (`4df5c34dc412`) | `eaop_iam_net` | `eaop_iam_redis_data` (`17.15kB`) |
| `d64cc1cfb5fd` | `eaop-iam-admin` | Up (healthy) | `unless-stopped` | `eaop-iam-admin` (`/home/reconcilex_ops/eaop-iam-admin/docker-compose.yml`) | `eaop-iam-admin-iam-admin` (`41800b1720a3`) | `eaop_iam_net` | — |
| `a322624e56ff` | `reconcilex-migrate` | Exited (0) | `no` | `reconcilex` | `8be00a1e5918` | `reconcilex_backend_net` | 一次性迁移容器（保留审计） |
| `9c6f91c1e6c7` | `reconcilex-frontend-builder` | Exited (0) | `no` | `reconcilex` | `93648839f8fc` | `reconcilex_default` | `reconcilex_frontend_dist` |
| `3fd5df442b29` | `eaop-iam-migrate` | Exited (0) | `no` | `eaop-iam` | `eaop-iam-iam-migrate` (`71f5b4aaba31`) | `eaop_iam_net` | 一次性迁移容器（保留审计） |

### 2.2 B 类：其他非 EAOP 项目容器（共 14 个：7 个运行中 + 7 个已停止 — **本阶段均未触碰，按需单独审批**）

| 归属项目 | 容器列表 | 当前状态 | 重启策略 | Compose 路径与数据依赖说明 |
|---|---|---|---|---|
| **Dify 1.12.1**（`proj=docker`） | `docker-nginx-1`, `docker-redis-1`, `docker-sandbox-1` (RW 172MB), `docker-weaviate-1`, `docker-web-1`, `docker-worker_beat-1` (RW 74.2MB) | **全部 Up（3 天前随宿主机重启拉起）** | `always` | `/home/yxj/ai0720/dify-1.12.1/docker/docker-compose.yaml`；全部以 bind mount 挂载至 `/home/yxj/ai0720/dify-1.12.1/docker/volumes/`（含 Redis、Weaviate 向量库、Sandbox 与证书）。**未获单独确认前严禁停止或删数据目录** |
| **SearXNG**（`proj=searxng`） | `searxng` (`2d019af7e3c6`) | **Up（3 天）** | `always` | `/root/searxng/docker-compose.yml`；bind `/root/searxng/core-config` + 匿名缓存卷 |
| **ai-talent-local**（`proj=ai-talent-local`） | `ai-talent-local-api-1`, `worker-1`, `web-1`, `redis-1`, `mysql-1` | Exited（4 天前） | `unless-stopped` | `/opt/ai-talent-platform/releases/0.7.7-105cc69c5095/deployment/compose.yaml`；绑定 3 个命名数据卷（含 `mysql-data` `334.9MB`） |
| **cbp-window-read-models** | `cbp-window-object-store` (`238c3a2b5e62`) | Exited (0)（4 天前） | `unless-stopped` | `/opt/cbp-window-20261111/read-models/compose.yml`；挂载 `cbp-window-read-models_milvus-objects` |
| **crossborder-workbench** | `crossborder-workbench` (`80583334778d`) | Exited (0)（4 天前） | `unless-stopped` | 无 Compose 标签，使用本地构建镜像 `crossborder-workbench:20261113-220731` (`348MB`) |

---

## 3. 36 个数据卷与 16 个网络三类分类表

### 3.1 数据卷分类（总计 36 个，`3.554 GB` — **本阶段 0 删除**）

| 分类 | 数量 | 数据卷明细与占用 | 处置策略 |
|---|---:|---|---|
| **A 类：EAOP 核心数据卷** | **8** | `reconcilex_pg_data` (`1.109GB`)、`reconcilex_redis_data` (`44.17MB`)、`reconcilex_shared_storage` (`170kB`)、`reconcilex_cold_archive` (`12.6kB`)、`reconcilex_frontend_dist` (`496kB`)、`reconcilex_duckdb_tmp` (`0B`)、`eaop_iam_pg_data` (`50.49MB`)、`eaop_iam_redis_data` (`17.2kB`) | **绝对保护，严禁删除** |
| **B 类：非 EAOP 明确归属卷** | **10** | `cbp-window_mysql` (`967.1MB`)、`cbp-window-read-models_neo4j` (`637.7MB`)、`ai-talent-local_mysql-data` (`334.9MB`)、`cbp-window-read-models_etcd` (`145MB`)、`cbp-window-read-models_milvus` (`26.13MB`)、`ai-talent-local_runtime` (`3.0MB`)、`cbp-window-read-models_neo4j-logs` (`477kB`)、`cbp-window-read-models_milvus-objects` (`37kB`)、`ai-talent-local_redis-data` (`5.9kB`)、`1ca337d3...`（SearXNG 缓存） | **含数据库/持久化用户数据，暂停删除，待单独审批** |
| **C 类：`UNKNOWN` 未知归属卷** | **18** | 9 个未挂载匿名哈希卷（`42f9e5c8...` 等，合计 < 300kB）+ `mysql_data` (`207.4MB`)、`neo4j_data` (`22.54MB`)、`neo4j_logs` (`4.33MB`)、`neo4j_conf`/`neo4j_import`、`nginxd`、`redis-practice-data`、`test`、`test_ai0720` | **标记 `UNKNOWN`，绝不删除** |

### 3.2 网络分类（总计 16 个 — **本阶段 0 删除**）
- **A 类（EAOP 核心网络，绝对保护）**：`reconcilex_backend_net`、`reconcilex_frontend_net`、`eaop_iam_net`（以及历史默认网 `reconcilex_default`）。
- **系统内置网络（绝对保护）**：`bridge`、`host`、`none`。
- **B 类（非 EAOP 项目网络）**：活跃中 `docker_default`、`docker_ssrf_proxy_network`、`searxng_default`；零挂载 `ai-talent-local_default`、`cbp-window-read-models_default`、`crossborder-workbench`、`docker_milvus-network`、`fastapi_net`、`milvus`。

---

## 4. 清理前 75 个镜像归属摘要

- **22 个容器活跃引用镜像**（含 EAOP 全部运行/退出镜像、`8be00a1e5918` 6 容器、Dify 6 容器镜像、SearXNG、`ai-talent-local` 现用版本、`crossborder-workbench`、`milvusdb/minio`）：**全部保留**。
- **30 个经交叉校验 `CONTAINERS=0` 的悬空 `<none>:<none>` 构建残留镜像**：**纳入首批零风险清理**。
- **13 个经交叉校验 `CONTAINERS=0` 的公开仓闲置非 EAOP 镜像**（`dify-plugin-daemon`、`milvus`、`llama.cpp`、`mysql:8.0`、`neo4j`、`attu`、`postgres:16-alpine`、`postgres:15-alpine`、`squid`、`redis:latest`、`etcd`、`busybox`、`hello-world`）：**纳入首批零风险清理**。
- **其余 10 个零容器镜像**：`reconcilex-frontend-builder:1.0.0`、`node:22-alpine`/`24.22.2`、`python:3.12-slim-bookworm`（EAOP 共享底座）、`ai-talent` 旧 tag（5 个）与本地自定义镜像 `my-fastapi:v1`（`140MB`）— **本批保留，不误删自定义镜像**。
