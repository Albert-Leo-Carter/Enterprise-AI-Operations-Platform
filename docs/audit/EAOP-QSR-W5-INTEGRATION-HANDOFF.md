# EAOP QSR-W5 集团集成交接单（Integration Handoff & `CMR-W5-01`）

- **交付窗口**：EAOP QSR-W5（C2R Docker + C3 PG16 DR + EAOP Console + ReconcileX 生产镜像契约）
- **交付分支**：`fix/qsr-w5-infra-c2r-c3-console`
- **基线提交**：`origin/integration/qsr-phase35@196cc6e`
- **代码验证 SHA**：`786b999`
- **交接日期**：2026-12-29

---

## 一、变更边界与受保护目录零触碰证明

### 1.1 允许目录内全部改动清单
- **`ai/{model-gateway,agent-engine}/`（仅 `health.py` 与对应单测）**：
  - `ai/model-gateway/app/core/health.py`
  - `ai/model-gateway/tests/test_health_readiness_c2r02.py`
  - `ai/agent-engine/app/core/health.py`
  - `ai/agent-engine/tests/test_health_readiness_c2r02.py`
- **`apps/eaop-console/`**：
  - `apps/eaop-console/security_headers.conf`（新增）
  - `apps/eaop-console/nginx.conf`
  - `apps/eaop-console/Dockerfile`
  - `apps/eaop-console/src/components/EChartBox.vue`
  - `apps/eaop-console/tests/echart_box_stage_b.spec.ts`（新增）
- **`apps/reconcilex/backend/Dockerfile*`**：
  - `apps/reconcilex/backend/Dockerfile.hybrid`
- **`infrastructure/`**：
  - `infrastructure/docker/c2-remediation/compose/docker-compose.reconcilex.c2r.yml`
  - `infrastructure/docker/c2-remediation/redis/redis-iam.c2r.conf`
  - `infrastructure/docker/c2-remediation/redis/redis-reconcilex.c2r.conf`
  - `infrastructure/docker/c2-remediation/redis/users.iam.acl.template`
  - `infrastructure/docker/c2-remediation/scripts/build_release_reconcilex.sh`
  - `infrastructure/docker/c2-remediation/scripts/rollback_c2_remediation.sh`
  - `infrastructure/docker/c2-remediation/templates/reconcilex.prod.env.example`（新增）
  - `infrastructure/docker/redis-reliability/docker-compose.test.yml`
  - `infrastructure/compose/docker-compose.c3-m3-m4-regression.yml`
  - `infrastructure/compose/docker-compose.c3-pg-pitr-src.yml`
  - `infrastructure/scripts/pg16_backup.sh`
  - `infrastructure/scripts/pg16_restore_verify.sh`
  - `infrastructure/scripts/pg16_pitr_verify.sh`
  - 删除 4 个冗余旧版文件：`docker-compose.phase3.hardened.yml`、`rollback_phase3.sh`、`redis-reliability/redis.conf`、`redis-reliability/users.acl.template`
- **`tests/scripts/`**：
  - `tests/scripts/test_pg16_backup_restore.py`
  - `tests/scripts/test_pg16_c307_m3_m4_regression_gates.py`
  - `tests/scripts/test_pg16_pitr_gates.py`
  - `tests/scripts/test_w5_c2r_int01_gates.py`（新增）
- **`docs/audit/`**：4 份 W5 交付报告（`IMPLEMENTATION`、`ACCEPTANCE`、`DEFECT-CLOSURE-MATRIX`、`INTEGRATION-HANDOFF`）。

### 1.2 受保护目录零触碰证明
- `shared/`：0 变更
- `.github/workflows/`：0 变更（新增 C3 Bash Linux CI 见下方 `CMR-W5-01`）
- `platform/iam/`：0 变更
- `apps/iam-admin/`：0 变更
- `apps/reconcilex/backend/app/`：0 变更
- `ai/*/app/{services,runtime,routing}/`：0 变更
- 现网 16 个核心容器、`E:\ReconcileX`、`main`、`develop`、`integration/qsr-phase35`：零触碰。

---

## 二、`CMR-W5-01`（CI 变更提报单 — 交总控落位 `.github/workflows/ci-pg16-dr-scripts.yml`）

- **提报编号**：`CMR-W5-01`
- **目标文件**：`.github/workflows/ci-pg16-dr-scripts.yml`（由集团总控窗口落位）
- **变更动因**：当前 `tests/scripts/` 未接入 GitHub Actions，且在真实 Linux `postgres:16-bookworm` 容器上运行 `pg16_backup.sh` → `pg16_restore_verify.sh` 端到端验证可直接持续守护 `C3-01..04` 与 `COR-05..07`。
- **建议工作流内容（可直接落位）**：

```yaml
name: CI - PG16 DR Scripts & C2R Infra Gates

on:
  push:
    branches: [main, develop, "integration/qsr-phase35", "fix/qsr-*"]
    paths:
      - "infrastructure/**"
      - "tests/scripts/**"
      - "apps/reconcilex/backend/Dockerfile*"
      - "apps/eaop-console/nginx.conf"
      - "apps/eaop-console/security_headers.conf"
      - ".github/workflows/ci-pg16-dr-scripts.yml"
  pull_request:
    branches: [main, develop, "integration/qsr-phase35"]
    paths:
      - "infrastructure/**"
      - "tests/scripts/**"
      - "apps/reconcilex/backend/Dockerfile*"
      - ".github/workflows/ci-pg16-dr-scripts.yml"

permissions:
  contents: read

jobs:
  pg16-dr-scripts-and-live-backup-restore:
    name: PG16 DR Script Unit Suite & Live PG16 Backup->Restore Verification
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0
        with:
          python-version: "3.12"
      - name: Install test dependencies
        run: pip install pytest pyyaml
      - name: Run full tests/scripts/ suite (C3-01..04 + C2R + INT-01 + CON-01 gates)
        run: pytest -v -rs tests/scripts/
      - name: Live PG16 container end-to-end backup -> restore_verify with built-in SQL assertions
        run: |
          set -euo pipefail
          docker run -d --name eaop-w5-ci-pg-src -e POSTGRES_PASSWORD=ci_pg_src_pwd postgres:16-bookworm
          docker run -d --name eaop-w5-ci-pg-dst -e POSTGRES_PASSWORD=ci_pg_dst_pwd postgres:16-bookworm
          for c in eaop-w5-ci-pg-src eaop-w5-ci-pg-dst; do
            for i in $(seq 1 30); do
              docker exec "$c" pg_isready -U postgres >/dev/null 2>&1 && break
              sleep 1
            done
          done
          docker exec -e PGPASSWORD=ci_pg_src_pwd eaop-w5-ci-pg-src psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "
            CREATE ROLE eaop_ai_app LOGIN NOSUPERUSER NOBYPASSRLS;
            CREATE DATABASE eaop_ai;
          "
          docker exec -e PGPASSWORD=ci_pg_src_pwd eaop-w5-ci-pg-src psql -U postgres -d eaop_ai -v ON_ERROR_STOP=1 -c "
            CREATE TABLE public.alembic_version (version_num varchar(32) PRIMARY KEY);
            INSERT INTO public.alembic_version VALUES ('0001_init_ci');
            CREATE TABLE public.w5_probe (id serial PRIMARY KEY, tenant_id uuid NOT NULL);
            ALTER TABLE public.w5_probe ENABLE ROW LEVEL SECURITY;
            ALTER TABLE public.w5_probe FORCE ROW LEVEL SECURITY;
          "
          OUT_DIR="$(mktemp -d)"
          chmod 700 "$OUT_DIR"
          BAK_LINE="$(bash infrastructure/scripts/pg16_backup.sh --mode isolated --instance eaop-w5-ci-pg-src --database eaop_ai --output-dir "$OUT_DIR" --min-free-mb 100 | grep '^BACKUP_DIR=')"
          BAK_DIR="${BAK_LINE#BACKUP_DIR=}"
          bash infrastructure/scripts/pg16_restore_verify.sh --backup-dir "$BAK_DIR" --source-db eaop_ai --target-container eaop-w5-ci-pg-dst --target-db eaop_w5_restore_verify --min-tables 2 --min-force-rls 1
          docker rm -f eaop-w5-ci-pg-src eaop-w5-ci-pg-dst
          rm -rf "$OUT_DIR"
```

---

## 三、跨窗口协同与后续事项提醒

1. **M3/M4 Dockerfile 同步打包 `shared/platform_core`**：
   - 本次 W5 严格未修改 `ai/{model-gateway,agent-engine}/Dockerfile`（避免与并行 W4 冲突），并在 `health.py` 中提供了同语义兜底；建议 W4 或总控集成时在 M3/M4 `Dockerfile` 中新增 `COPY shared/platform_core /shared/platform_core` 并将 `/shared/platform_core` 加入 `PYTHONPATH`。
2. **`ci-deploy-readiness.yml` 补充无尾斜杠 403 用例（可选交总控）**：
   - `apps/eaop-console/nginx.conf` 已通过正则统一封堵 `/internal`、`/iam-api/internal`、`/iam-api/api/v1/internal` 等无尾斜杠路径，并经 `test_w5_c2r_int01_gates.py` 与 `ci-deploy-readiness.yml` 实测；总控可在后续维护中向 `ci-deploy-readiness.yml` 的 `for blocked` 列表补充无尾斜杠路径。
3. **CentOS VM Slot 4 L6 隔离容器实测排期**：
   - 待 W4 释放 CentOS VM 后，按 `eaop-w5-*` 独立命名执行 4 项 L6 实测并补签 `COR-03`~`COR-07` 实测日志：① `celery-beat` 杀进程转 `unhealthy`；② 双实例备份 → `pg16_restore_verify.sh` 真实库内断言；③ `docker inspect` + `ps` 零明文审计；④ `build_release_reconcilex.sh` 构建离线 `import eaop_platform_core, eaop_iam_sdk`。
4. **`CON-02`（三前端 `HttpOnly` Cookie 迁移）**：按要求本阶段未触碰，留待 W4+W5 合并验收后按独立双模方案实施。
