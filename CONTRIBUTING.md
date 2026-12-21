# Contributing to EAOP (Enterprise AI Operations Platform)

欢迎参与 **EAOP** 集团级平台的工程建设。为保障金融级稳定性、数据一致性与多团队协作质量，所有代码提交与文档变更须严格遵守以下规范。

---

## 1. Git 分支管理规范

- `main`：稳定主干分支，仅接受经过完整审查与全量回归测试的合并，禁止直接 `git push --force`。
- `develop`：日常集成分支，用于汇聚已完成的功能与修复。
- `feature/<scope>-<name>`：新功能开发分支（例如 `feature/reconcilex-sftp-retry`、`feature/ai-model-gateway`）。
- `fix/<scope>-<name>`：缺陷与安全问题修复分支（例如 `fix/reconcilex-carryover-aging`）。

## 2. Commit Message 规范（Conventional Commits）

格式：`<type>(<scope>): <subject>`

- `feat`: 新功能
- `fix`: 缺陷修复
- `arch` / `docs`: 架构设计与文档
- `sec`: 安全加固
- `perf`: 性能优化
- `test`: 测试补充
- `chore`: 工程配置、CI、依赖维护

示例：`chore: initialize EAOP monorepo with ReconcileX`

## 3. 工程质量与安全红线

1. **严禁提交任何敏感信息**：`.env`、真实数据库密码、JWT Secret、Fernet Key、LLM API Key、SSH 私钥、本地 SQLite/Parquet 数据文件严禁进入 Git 仓库。
2. **金额与数据一致性铁律**：所有资金/数量核算必须使用 `Decimal`（银行家舍入 `ROUND_HALF_EVEN`），禁止浮点和 LLM 参与金额计算。
3. **多租户与权限边界**：涉及数据库表结构变更必须同步审核 Alembic 迁移方案、`FORCE RLS` 策略及不可篡改触发器；禁止绕过 RBAC 与 SoD 职责分离校验。
4. **测试诚实原则**：修改代码后必须运行对应测试套件，严禁通过删除/跳过测试用例或屏蔽异常来伪造通过。
5. **诚实标注模块状态**：文档与 README 必须清晰区分「已实现 / 正在建设 / 未来规划」，禁止将规划占位模块描述为已实现。
