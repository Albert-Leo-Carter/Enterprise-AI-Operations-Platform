# EAOP Enterprise Intelligence Center (`apps/eaop-console`)

**第一层：EAOP 集团统一门户** — 基于 Vue 3 + TypeScript + Vite + Element Plus Dark + Pinia + Vue Router + Axios + ECharts + VueUse + Tailwind CSS 构建的高级科技感集团智能运营指挥中心。

## 架构定位与边界
- **只负责第一层统一体验与控制面入口**，不承载 ReconcileX 对账业务明细或重复建设 IAM 后台逻辑。
- **100% 接入 `platform/iam/`**：统一 RS256 认证、Single-Flight Refresh Token 一次性轮换、集团总部只读监管视角与子公司零越权隔离。
- **诚实数据原则**：所有实时运营指标来自真实 IAM 接口；M3–M7 共享 AI 平台后端接口已建立严格 TypeScript 契约并显式标明未接入状态，绝不伪造数据。

## 本地开发与测试

```bash
cd apps/eaop-console
npm install
npm run typecheck
npm run test
npm run build
npm run dev
```

默认开发端口：`8092`。
