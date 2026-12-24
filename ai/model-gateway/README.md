# EAOP Unified Model Gateway (`ai/model-gateway`)

**第二层：集团共享 AI 平台 — 统一大模型接入、路由、安全密钥、限流与精确计费网关**

## 核心能力
- **8 大主流供应商协议适配器 + 离线 Mock**：`openai`、`openai_compatible`、`qwen`、`deepseek`、`gemini`、`claude`、`vllm`、`ollama`、`mock`。
- **8 种智能路由策略与错误分级故障切换**：显式指定、按任务类型、按能力过滤、租户策略、最低成本、最低延迟、高可用与故障回退；严格区分可重试错误与 400/ReadTimeout 防重复计费。
- **MultiFernet 密钥托管**：数据库零明文、支持多主密钥无损轮换与版本管理、每次解密访问写入 Append-Only `ai_key_access_audits`。
- **Redis 7 共享滑动窗口限流**：严格使用 `eaop:ai:gateway:` 前缀、独立 ACL 用户契约、禁止 `FLUSHDB/FLUSHALL`。
- **多币种精确 Decimal(18,6) 成本核算**：支持价格版本与生效时间，银行家舍入，严禁跨币种直接相加。
- **统一 5 事件 SSE 流式输出**：`message_start`、`content_delta`、`usage`、`message_complete`、`error`，妥善处理断开/取消并确保最终 Token 与成本入账。
- **EAOP IAM 零信任集成 + PG16 `eaop_ai` 逻辑库 `FORCE RLS` + Append-Only 触发器**。

## 本地运行与测试

```bash
cd ai/model-gateway
pytest -v
uvicorn app.main:app --host 127.0.0.1 --port 8095
```
