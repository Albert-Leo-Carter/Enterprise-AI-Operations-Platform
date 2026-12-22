# ReconcileX（EAOP 首个正式业务子系统 · V1.2.1）

AI 驱动的跨系统数据对账与异常处理平台（电商订单系统 OMS ↔ 支付系统 Payment ↔ ERP 系统），位于 EAOP 集团 Monorepo 的 `apps/reconcilex/` 目录，保持完全独立运行与容器化部署能力。

## 核心架构铁律

1. **计算与推理分离**：所有数据清洗、汇总、匹配与差异计算 100% 由确定性引擎（DuckDB + Python `Decimal` + Pandas）执行，严禁把 AI 当作对账计算引擎。
2. **金融级数值精度**：全链路金额严格使用 `NUMERIC(18, 4)` / `Decimal` 与 **银行家舍入（`ROUND_HALF_EVEN`）**，REST API JSON 金额统一字符串传输。
3. **纵深多租户隔离**：JWT 租户上下文 + PostgreSQL 行级安全策略（RLS） + Redis Key 租户前缀 + 隔离目录与单任务 DuckDB 沙箱。
4. **人机权责硬边界**：AI 仅负责只读取证与生成建议草案；敏感操作必须经人工分级审批授权（默认低风险 `≤ 10,000.00` 元 L1 单级审批，中风险 `10,000.01 ~ 50,000.00` 元 L1+凭证，高风险 `> 50,000.00` 元 L1+L2 双人复核，且严格执行职责分离 SoD）。
5. **三方与独立两方核对**：V1.0 原生支持 `ORDER_PAYMENT`、`ORDER_ERP`、`PAYMENT_ERP` 独立两方对账及 `THREE_WAY` 三方联合对账。

## 目录结构

- `backend/`：FastAPI + SQLAlchemy 2.0 + Alembic + Celery + Pandas + DuckDB + LangGraph
- `frontend/`：Vue3 + TypeScript + Vite + Pinia
- `nginx/`：Nginx 反向代理与前端静态托管配置
- `docker-compose.yml`：完整多容器编排（Nginx / API / 4 队列 Celery Workers / Beat / PostgreSQL 16 / Redis 7）

## 快速启动（Docker）

```bash
cp .env.example .env
docker compose up -d --build
```

- 前端入口：`http://localhost:8088`
- 后端 OpenAPI 文档：`http://localhost:8088/api/docs`（仅 `APP_ENV=development` 开启）

## 本地开发（阶段一）

### 后端

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### 前端

```bash
cd frontend
npm install
npm run dev
```

### 运行测试

```bash
cd backend
pytest -v
```

### 虚拟机 PostgreSQL 16 + Redis 7 独立联调（`infra/vm-infra`）

针对已有业务的 CentOS 虚拟机，可使用隔离编排配置 [infra/vm-infra/docker-compose.yml](infra/vm-infra/docker-compose.yml)（独立网络、独立卷、仅绑定 `127.0.0.1:5432` 与 `127.0.0.1:6379`）启动 PG16 与 Redis 7：

```bash
cp infra/vm-infra/.env.example infra/vm-infra/.env  # 填入高强度随机密码
docker compose -f infra/vm-infra/docker-compose.yml up -d
MIGRATION_DATABASE_URL="postgresql+psycopg://reconcilex_owner:<OWNER_PWD>@127.0.0.1:5432/reconcilex" alembic upgrade head
PG16_TEST_APP_URL="postgresql+psycopg://reconcilex_app:<APP_PWD>@127.0.0.1:5432/reconcilex" \
REDIS7_TEST_URL="redis://:<REDIS_PWD>@127.0.0.1:6379/0" pytest -v tests/test_pg16_live_rls.py
```
