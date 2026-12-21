# EAOP 统一 AI 平台架构（AI Platform Architecture）

> 本文档阐述 EAOP 集团级 AI 平台的技术蓝图，并严格标明 **已实现**（在 ReconcileX 内落地）与 **未来规划**（集团化公共服务）的界限。

---

## 1. 核心设计哲学：确定性内核 + 可控 AI 代理

企业级运营场景（财务对账、供应链履约、金融风控）对准确性与合规性零容忍。EAOP 的 AI 架构坚持三条不可妥协的铁律：

1. **绝不用 AI 做确定性计算**：所有金额加减、匹配聚合、容差判断与守恒校验均由确定性引擎（DuckDB / SQL / `Decimal`）完成，AI 仅处理“非结构化证据理解、相似历史案例归因、处置建议起草”。
2. **AI 零写账边界（Read-Only Agent）**：AI 虚拟身份（`SYSTEM_AI_AGENT`）在权限层与工具层均被锁定为只读，不能直接审批、修改账本或触发外部履约写接口。
3. **结构化输出 + 确定性护栏（Guardrail）**：AI 生成的任何处置建议必须通过确定性护栏校验（引用真实存在的证据记录 ID、动作类型在白名单内、金额格式严格为 4 位小数字符串），不通过则拦截并降级为人工排查。

---

## 2. 逻辑架构图

```mermaid
flowchart LR
    subgraph APP["业务应用调用方"]
        RX["ReconcileX 异常与聚类归因<br/>【已实现】"]
        OTHER["未来业务应用<br/>【未来规划】"]
    end

    subgraph ORCH["Agent 运行与编排层（ai/agent-engine · ai/orchestration）"]
        LG["LangGraph 有状态工作流<br/>证据检索 -> 规则查验 -> 归因推理 -> 护栏校验<br/>（ReconcileX 内 【已实现】 · 平台化 【未来规划】）"]
        MULTI["多 Agent 协同编排<br/>【未来规划】"]
    end

    subgraph KNOW["知识与记忆层（ai/knowledge-base · ai/rag-engine · ai/memory）"]
        KB["企业制度/SOP/历史案例库 【未来规划】"]
        RAG["混合检索 + 溯源重排 RAG 【未来规划】"]
        MEM["租户隔离短/长期记忆 【未来规划】"]
    end

    subgraph GW["统一模型网关（ai/model-gateway）"]
        MOCK["Mock 确定性推理适配<br/>【已实现于 ReconcileX】"]
        REAL["OpenAI / Gemini / DeepSeek / 私有化 vLLM 路由<br/>配额 · 限流 · 脱敏 · 审计 【未来规划】"]
    end

    RX --> LG
    OTHER -.-> MULTI
    LG --> MOCK
    LG -.-> REAL
    LG -.-> RAG
    MULTI -.-> MEM
    RAG -.-> KB
```

---

## 3. 能力落地状态划分

### 3.1 已实现能力（位于 `apps/reconcilex/backend/app/ai/`）
- **LangGraph 确定性状态机**：实现单笔异常归因与同类聚类 5 样本归因工作流（通过 Celery `q_ai_analysis` 队列异步执行，与主 API 解耦）。
- **只读证据工具集**：只读拉取三方标准化流水、对账规则快照、差异明细与同租户历史相似处置记录。
- **确定性安全护栏（Guardrail）**：强制校验 `cited_record_ids` 真实性、风险等级与审批级别映射、禁止 AI 自批或越权写入。
- **先开发后接入网关接口**：`llm_gateway.py` 已抽象统一推理调用接口，默认 `LLM_PROVIDER=mock` 确保离线零成本稳定运行，后续可无侵入切换真实大模型。

### 3.2 正在建设
- 集团级 AI 调用规范与 Prompt/Guardrail 审计标准（规划沉淀至 `docs/standards/`）。

### 3.3 未来规划（`ai/` 集团公共服务）
- **`ai/model-gateway/`**：多厂商模型统一适配、密钥统一 MultiFernet/KMS 加密、租户级 Token 预算控制、PII 敏感字段脱敏代理与全量调用审计。
- **`ai/knowledge-base/` & `ai/rag-engine/`**：接入财务准则、渠道手续费规则、ERP 错误码手册与历史高置信度已闭环处置记录，基于 PGVector/混合检索提供强引用溯源。
- **`ai/memory/`**：区分会话短期记忆与租户级业务实体记忆，支持合规遗忘与隔离审计。
- **`ai/agent-engine/` & `ai/orchestration/`**：面向集团多业务线沉淀通用 Agent 模板与跨系统多 Agent 协作编排。
