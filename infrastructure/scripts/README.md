# 运维脚本库（Scripts）

EAOP 基础设施标准运维脚本目录：

- `pg16_backup.sh`（Phase 3.5 C3-02）：PostgreSQL 16 双实例三库统一备份脚本（支持 `eaop-iam-postgres` / `reconcilex-postgres` 与隔离模式 `eaop-c3-*`、单库/全量、全局角色、`SHA256SUMS`、磁盘门禁、安全路径/权限守卫、`--dry-run` 与受控保留策略）。
- `pg16_restore_verify.sh`（Phase 3.5 C3-02）：PostgreSQL 16 备份完整性校验与隔离恢复验证脚本（强制拒绝所有生产容器/生产库目标、校验 `SHA256SUMS` / `PGDMP` 格式 / `pg_restore --list` / PG 主版本兼容性 / 全局角色并输出 JSON 验证报告）。
- `rollback_phase3.sh`（Phase 3.5 C2，位于 `feature/phase35-docker-reliability`）：Phase 3 三服务非破坏性单服务/全量回滚脚本。
