# EAOP CentOS 虚拟机 Docker 安全清理与磁盘治理报告

**执行日期**：2026-12-25  
**治理目标**：将根分区 `/dev/sda2`（`35G`）使用率从 `93%`（仅剩 `2.5G`）安全降至 `< 80%`（理想 `< 75%` 且可用 `> 5 GB`），**绝对保护 EAOP 13 个核心容器、8 个数据卷、3 个核心网络以及所有含用户数据的非 EAOP 卷与未知归属资源**。

---

## 1. 清理前后核心指标对比（全部为实测输出）

| 指标 | 清理前（实测） | 清理后（实测） | 实际净变化 | 目标达标状态 |
|---|---:|---:|---:|---|
| 根分区 `/` 容量 | `35G` | `35G` | — | — |
| 根分区 `/` 已用 | `31G` | **`23G`** | **`-8.0G`（表观）** | — |
| 根分区 `/` 可用 | `2.5G` | **`10G`** | **`+7.5G` 净释放** | **超额达标（> 5G 目标）** |
| 根分区 `/` 使用率 | `93%` | **`70%`** | **`-23 个百分点`** | **超额达标（优于 < 75% 理想目标）** |
| Docker Images 总数 / 占用 | `75` 个 / `15.71 GB` | **`33` 个 / `8.435 GB`** | **`-42` 个 / `-7.275 GB`** | PASS |
| Docker Build Cache 占用 | `220.1 MB`（+ `1.261 GB` 被悬空镜像锁定） | **`0 B`** | **`-1.481 GB`** | PASS |
| Docker Containers 总数 / 运行数 | `30` / `20` | **`30` / `20`** | **0 删除（零业务扰动）** | PASS |
| Docker Local Volumes 总数 / 占用 | `36` / `3.554 GB` | **`36` / `3.554 GB`** | **0 删除（零数据风险）** | PASS |
| EAOP 核心容器运行数 | `13 / 13` | **`13 / 13`（全部 Up/healthy）** | 零影响 | **PASS** |

---

## 2. 首批安全清理执行明细（Batch 1 – Batch 4）

> **纪律合规证明**：全程仅使用 Docker 官方精细管理命令（`docker builder prune -f` 与指定无引用 ID 的非强制 `docker rmi`）；**严禁并零执行** `docker system prune -a --volumes`、`docker volume prune`、`docker network prune`、`docker rmi -f $(...)` 或 `rm -rf /var/lib/docker`。

| 批次 | 清理对象类型 | 名称 / ID 明细 | 归属 | 依赖关系核验 | 删除风险 | 实测释放空间 | 恢复方式 |
|---|---|---|---|---|---|---:|---|
| **Batch 1** | Build Cache | 全部未活跃构建缓存条目（`docker builder prune -f`） | 构建缓存 | 0 活跃构建 | **零风险** | `220.1 MB` | 下次 `docker compose build` 自动重建 |
| **Batch 2** | 30 个零引用悬空镜像 | `1fc2f7a3629c`、`f7eed65a369c` 等 30 个 `<none>:<none>`（已交叉核验跳过 `8be00a1e5918` 与 `93648839f8fc`） | 历史构建残留 | **0 容器引用**（交叉核验 `overlap=set()`） | **零风险** | 解除 `1.261 GB` 共享层锁定 | 重新构建即可复现 |
| **Batch 3** | 12 个成功删除的零引用公开仓非 EAOP 镜像 | `langgenius/dify-plugin-daemon:0.5.3-local` (`c138e8c0e115`, `1.49GB`)、`milvusdb/milvus:v2.6.25` (`e7d72d359de8`, `961MB`)、`ghcr.io/ggml-org/llama.cpp:server` (`577e9cd983a5`, `850MB`)、`mysql:8.0` (`6cd09145362d`, `799MB`)、`neo4j:latest` (`d81d424580c3`, `649MB`)、`zilliz/attu:latest` (`9f0d732e52f1`, `342MB`)、`postgres:16-alpine` (`f67ed0fd7192`, `307MB`)、`postgres:15-alpine` (`aad6289ca337`, `292MB`)、`ubuntu/squid:latest` (`f49c57d20819`, `205MB`)、`redis:latest` (`3bd8c109f88b`, `137MB`)、`quay.io/coreos/etcd:v3.5.25` (`ce1ffcaa22b9`, `64.7MB`)、`busybox:latest` (`c6348fa86ba0`, `4.45MB`)；另 `hello-world` (`e2ac70e7319a`, `10kB`) 因多标签冲突由非强制 `docker rmi` 安全跳过 | 非 EAOP 历史项目 | **0 容器引用**（运行/停止容器均无依赖） | **零风险** | `~6.1 GB` 镜像层净释放 | 随时 `docker pull <repo>:<tag>` 恢复 |
| **Batch 4** | 解锁后的 Build Cache | Batch 2 释放悬空镜像后解锁的 158 条死缓存（`docker builder prune -f`） | 构建缓存 | 0 活跃构建 | **零风险** | `1.261 GB` | 下次构建自动生成 |

---

## 3. 清理后健康核验结果（M5-PRE-10 — 全部 **PASS**）

1. **EAOP 全部 13 个核心容器运行状态**：
   - `reconcilex-api` (`Up 2 days (healthy)`)、`reconcilex-postgres` (`Up 3 days (healthy)`)、`reconcilex-redis` (`Up 3 days (healthy)`)、`reconcilex-nginx` (`Up 3 days`)、`reconcilex-worker-reconcile`、`reconcilex-worker-ai`、`reconcilex-worker-reverify`、`reconcilex-worker-ingest`、`reconcilex-celery-beat` (`Up 3 days`)
   - `eaop-iam-api` (`Up 2 days (healthy)`)、`eaop-iam-postgres` (`Up 3 days (healthy)`)、`eaop-iam-redis` (`Up 3 days (healthy)`)、`eaop-iam-admin` (`Up 2 days (healthy)`)
2. **EAOP 全部 8 个数据卷完整核验**：`reconcilex_pg_data`、`reconcilex_redis_data`、`reconcilex_shared_storage`、`reconcilex_cold_archive`、`reconcilex_frontend_dist`、`reconcilex_duckdb_tmp`、`eaop_iam_pg_data`、`eaop_iam_redis_data` 全部完好（全宿主机 36 卷 0 删）。
3. **实时业务健康探针**：
   - `GET http://127.0.0.1:8088/health/ready` → `{"status":"ready","service":"ReconcileX","database":"ok","redis":"ok"}`
   - `GET http://127.0.0.1:8090/health/ready` → `{"status":"ready","service":"EAOP-IAM","database":"ok","signing_key":"ok","redis":"ok"}`
   - `GET http://127.0.0.1:8091/` → `HTTP 200`

---

## 4. 待单独确认的二阶段可选清理清单（本阶段严格暂停未执行）

当前根分区已降至 **`70%`（`10G` 可用）**，已满足安全基线。若未来部署 M3 Model Gateway、M4 Agent Engine、EAOP Console 及 M5 时需要更大空间，可从以下清单中按需逐项单独批准（**未经确认绝不执行**）：

| 可选项目 | 涉及资源 | 预计可释放 | 风险与前置要求 |
|---|---|---:|---|
| **备选 1：停止并移除 Dify 1.12.1 + Weaviate 容器及镜像** | 6 运行中容器（`docker-nginx-1`/`redis`/`sandbox`/`weaviate`/`web`/`worker_beat`）+ 镜像（`dify-api` 2.67G、`dify-sandbox` 578M、`dify-web` 392M、`weaviate` 161M、`nginx:latest` 162M、`redis:6-alpine` 28M） | `~4.2 GB`（含 246MB 容器可写层） | 须先备份 `/home/yxj/ai0720/dify-1.12.1/docker/docker-compose.yaml`（脱敏副本）并**保留 `/home/yxj/ai0720/dify-1.12.1/docker/volumes/` 宿主机用户数据不删** |
| **备选 2：清理已停止 4 天的 `ai-talent-local` 历史镜像与容器** | 5 个已停止容器 + `ai-talent-*` 7 个镜像 + `mysql:8.4.13` (810M) + `redis:7.4.12-alpine` | `~2.1 GB` | **保留 `ai-talent-local_mysql-data` (`334.9MB`) 等数据卷**，除非您单独批准销毁其数据库卷 |
| **备选 3：清理已停止 `cbp-window` / `crossborder-workbench` / `my-fastapi:v1`** | 2 个已停止容器 + 3 个镜像 | `~667 MB` | `crossborder-workbench` 与 `my-fastapi:v1` 为本地构建镜像，删除前须确认原 Dockerfile 源码可重建；数据卷 `cbp-window_mysql` (`967MB`) 与 `cbp-window-read-models_neo4j` (`638MB`) 须单独审批 |
| **备选 4：停止并移除 `searxng`** | 1 运行中容器 + `searxng:latest` (`264MB`) | `~264 MB` | 保留 `/root/searxng/` 配置 |
| **C 类 `UNKNOWN` 卷（18 个）** | `mysql_data` (`207MB`)、`neo4j_data` (`22.5MB`)、匿名哈希卷等 | — | **未知归属，严格禁止删除** |

---

## 5. 长期磁盘扩容方案（权威备选，无需强删数据）

`lsblk` 实时巡检证实虚拟机底层虚拟磁盘 `/dev/sda` 总容量为 **`60 GB`**，但当前已分区仅占 `40 GB`（`sda1=1G` + `sda2=35G` + `sda3=4G`），尚有 **`20 GB` 未分配原生磁盘空间**。后续如需在虚拟机上同机部署 M3 + M4 + Console + M5 全栈，推荐在维护窗口由管理员执行以下无损扩容方案（优先于清理未知卷）：

1. **推荐方案（零动 `sda2`/swap）**：在 `/dev/sda` 尾部 20G 未分配空间新建 `/dev/sda4`（XFS/ext4），挂载至 `/mnt/eaop-docker`，停服务维护窗口内用 `rsync -aAX` 迁移 `/var/lib/docker` 并在 `/etc/docker/daemon.json` 配置 `"data-root": "/mnt/eaop-docker"`（或挂载为独立数据盘专供 EAOP AI 容器与冷归档）。
2. **备选方案**：在单用户/离线窗口下临时 `swapoff /dev/sda3`、将 swap 后移至盘尾、扩展 `/dev/sda2` 分区并执行 `xfs_growfs /` 或 `resize2fs /dev/sda2`（将根分区直接由 `35G` 扩至 `55G`）。
