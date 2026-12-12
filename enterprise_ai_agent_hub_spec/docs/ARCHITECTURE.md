# 技术架构与工程规格 V1.1

## 当前实现技术架构图（2026-12-08）

本图依据当前仓库实现整理，适合后端课程讲解。下文原有 V1.1 章节保留为设计基线；涉及当前运行方式时，以本节与对应源码为准。

可单独编辑的 [Mermaid 架构图源文件](diagrams/technical-architecture.mmd)。箭头表示主要调用或数据依赖，不代表所有模块均为独立部署服务。

```mermaid
flowchart TB
    U["用户入口 / 接口文档"] --> API

    subgraph BACKEND["Python 后端应用 · 模块化单体"]
        API["FastAPI 接口层<br/>Pydantic 校验 · JWT 身份 · 权限检查"]
        API --> BIZ["业务服务层<br/>采购申请 · 审批任务 · 站内信 · 审计"]
        API --> CHAT["聊天与需求解析"]
        API --> KB["知识库服务<br/>上传 · 解析 · 切块 · 检索"]
        API --> HAR["Mini Agent Harness<br/>工具白名单 · 超时 · 重试 · 执行轨迹"]

        BIZ --> ANALYSIS["采购分析工作流<br/>LangGraph + 五个 LangChain Agent"]
        BIZ --> APPROVAL["人工审批工作流<br/>LangGraph 暂停与恢复"]
        PROMPT["提示词工程与输出契约<br/>任务指令 · 证据边界 · Schema 校验"]
        PROMPT -.-> CHAT
        PROMPT -.-> ANALYSIS
        ANALYSIS --> EVIDENCE["只读工具与证据读取<br/>制度 · 库存 · 报价 · 供应商"]
        HAR --> EVIDENCE
        EVIDENCE --> KB
        EVIDENCE --> MCP["MCP Client / Server<br/>本地 stdio"]
    end

    CHAT --> LLM["Ollama 对话模型<br/>默认 qwen2.5:7b"]
    ANALYSIS --> LLM
    KB --> EMB["Ollama 向量模型<br/>默认 bge-m3"]
    EMB --> VEC[("Chroma 持久化向量索引")]
    KB --> VEC
    KB --> FILES[("本地文件存储<br/>上传的原始文档")]

    BIZ --> PG[("PostgreSQL 16<br/>业务数据 · 文档元数据 · 运行记录")]
    KB --> PG
    MCP --> PG
    ANALYSIS --> CP[("PostgreSQL Checkpoint<br/>工作流状态与恢复位置")]
    APPROVAL --> CP
    EVIDENCE --> WEB["外部公开搜索与商品页面"]
```

### 课堂讲解顺序

1. **请求入口**：FastAPI 接收请求，Pydantic 校验输入，JWT 和权限依赖确认操作身份与资源范围。
2. **业务规则**：服务层控制金额、申请状态、审批流转和通知；AI 不决定审批结果。
3. **AI 分析**：五个专业 Agent 依次完成需求分析、供应商调查、价格分析、风险评估和报告生成。分析图与人工审批图相互独立。
4. **证据与存储**：知识库把文档解析、切块并向量化；Chroma 用于相似度检索，PostgreSQL 保存业务数据和文档元数据，原始文件保存在本地持久化目录。
5. **人工审批与恢复**：审批图在等待人工决定时暂停，通过 PostgreSQL Checkpoint 保存执行位置；业务表保存权威审批状态，不能用检查点替代业务授权校验。

### 部署边界

- 当前 Docker Compose 包含 `frontend`、`api`、`db` 三个服务；后端采用模块化单体。
- Ollama 默认在宿主机运行，API 容器通过 `host.docker.internal:11434` 访问。
- Chroma 使用嵌入式持久化客户端，索引和上传文件分别挂载持久化卷，没有单独的 Chroma 容器。
- Checkpoint 默认与业务数据使用同一 PostgreSQL 服务，图中分开表示不同的数据职责。
- 知识库索引、采购分析和供应商资料提取由应用生命周期启动后台工作器；当前运行不依赖 Redis 或 Celery。
- Mini Agent Harness 与采购分析工作流各有执行限制，图中不表示所有采购分析必须经过 Harness。MCP 采用本地 stdio 通信。

### 对照源码

| 架构部分 | 主要源码入口 |
| --- | --- |
| API 与后台工作器启动 | [`backend/app/main.py`](../../backend/app/main.py) |
| 业务规则与生命周期 | [`backend/app/services/`](../../backend/app/services/) |
| 五个专业 Agent 与分析图 | [`specialists.py`](../../backend/app/analysis/specialists.py)、[`graph.py`](../../backend/app/analysis/graph.py) |
| 人工审批图 | [`backend/app/agent/graph.py`](../../backend/app/agent/graph.py) |
| 知识库检索与向量存储 | [`service.py`](../../backend/app/rag/service.py)、[`vector_store.py`](../../backend/app/rag/vector_store.py) |
| 模型适配入口 | [`backend/app/llm/factory.py`](../../backend/app/llm/factory.py) |
| Harness 与 MCP | [`runner.py`](../../backend/app/harness/runner.py)、[`server.py`](../../backend/app/mcp/server.py) |
| 提示词、证据约束与结构化输出 | [`ollama.py`](../../backend/app/llm/ollama.py)、[`specialists.py`](../../backend/app/analysis/specialists.py)、[`analysis.py`](../../backend/app/schemas/analysis.py) |
| 容器与持久化配置 | [`compose.yaml`](../../compose.yaml) |

## 1. 技术选型

本节按 2026-12-08 仓库源码更新，区分框架依赖、项目自研组件和工程方法。依赖版本以 `backend/pyproject.toml` 为准；不是对上游最新版本的推荐。

| 层次 | 当前选择 | 在本项目中的用途与边界 |
| --- | --- | --- |
| 后端与业务数据 | Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2、Alembic、PostgreSQL 16 | 接口、输入校验、持久化与迁移；金额、授权、审批和状态转换由后端确定性代码控制。 |
| 专业 Agent | LangChain 1.5.2、langchain-core 1.8.4、langchain-ollama 1.1.0 | `create_agent` 构建需求、供应商、价格、风险、报告五个 Agent；`StructuredTool` 提供只读证据，`ToolStrategy` 约束结构化输出。 |
| 工作流 | LangGraph 1.2.16、langgraph-checkpoint-postgres 3.2.0 | 分析图按五阶段顺序执行；独立审批图通过 `interrupt` / `Command` 等待并恢复人工决定。检查点不代替业务权限与状态校验。 |
| 模型与嵌入 | 本地 Ollama，默认 qwen2.5:7b 与 bge-m3；显式 Mock 模式 | 需求提取通过模型适配器调用，专业 Agent 通过 `ChatOllama` 调用；测试 Mock 与真实模型结果分别标注。 |
| RAG 与文件 | 文档解析、切块、Ollama Embedding、Chroma、本地文件目录 | 检索授权范围内的制度和资料，保留来源；不把检索结果当成业务授权或真实审批决定。 |
| 工具协议 | MCP Python SDK 1.30.0，本地 stdio Server / Client | 暴露和调用库存、报价等只读工具；MCP 协议本身不等于鉴权。 |
| 工具执行治理 | 项目自研 Mini Agent Harness、Tool Registry | 工具白名单、角色及策略、参数校验、调用配额、步数、超时、有限只读重试、脱敏与轨迹。它不是额外安装的 Harness 产品，也不是 LLM 规划器。 |
| 提示词工程 | 角色与阶段任务、事实/证据边界、示例、Schema、校验与有限修复 | 需求提取不得补造用途；专业 Agent 先读证据、只引用允许 ID、只推荐合格候选。提示词不能代替后端鉴权。当前主要内联在 Python 源码，尚无独立提示词管理平台。 |
| 测试与运行 | Pytest、httpx、Ruff、Docker Compose | 分开验证规则、Mock 模型/传输、真实模型和数据库集成；当前后台工作器运行不依赖 Redis 或 Celery。 |
| 界面 | Vue3、Vite、TypeScript | 供业务演示使用；本轮教学只讲后端。 |

### 1.1 LangChain、LangGraph、Harness 与提示词的分工

- **LangChain**：构建单个专业 Agent 内部的模型、消息、工具调用和结构化输出循环。不是本项目所有模型请求的统一入口；需求提取另有适配器。
- **LangGraph**：编排 Agent 之间的顺序以及人工审批图的暂停、恢复。五个 Agent 当前顺序协作，不是并行自治系统。
- **Agent Harness**：约束一个已规划的工具调用列表能否执行、执行多久、如何失败及记录。当前主要由工具测试等受限执行入口使用；不能写成所有专业 Agent 都经过同一个 Harness。
- **提示词工程**：用系统指令、阶段任务和授权证据规定模型怎么理解输入、如何引用与输出；再由 Schema、证据 ID 和业务规则核验结果。它属于工程方法，应在选型与课程中单列，不应伪写成某个 Python 包。
- **MCP**：规定工具如何被发现与调用；**RAG**：准备和检索知识证据。二者均需要授权、校验与审计配合。

### 1.2 当前实现位置与未实现范围

| 内容 | 源码定位 | 当前范围 |
| --- | --- | --- |
| 专业 Agent 与提示词 | `backend/app/analysis/specialists.py`：`INSTRUCTIONS`、`TASKS`、`run_specialist` | 工具读证据、输出契约、引用校验及有限修复已实现。 |
| 需求提取提示词 | `backend/app/llm/ollama.py`：`system_prompt`；`openai_compatible.py`：`extract_purchase_intent` | 缺失事实填 null、结构化解析及最多一次格式修复。OpenAI-compatible 适配类保留，但当前配置和工厂只选择 `ollama` / `mock`，不是已启用的第三种运行模式。 |
| 工具执行治理 | `backend/app/harness/runner.py`、`redaction.py`、`backend/app/tools/registry.py` | 有界只读执行与运行轨迹；不负责自动规划，也不承诺任意任务自动恢复。 |
| 调优与评估 | 现有单测、集成测试、课程固定问题集 | 独立 Prompt Registry、自动提示词搜索、完整线上 A/B 与质量看板未实现，不能当作已有功能。 |

### 1.3 六天课程中的位置

第 1 天在需求与架构中建立上述分工；第 2—3 天先完成输入、身份、业务规则与状态约束；第 4 天讲提示词与 RAG 证据；第 5 天讲 LangChain 专业 Agent、LangGraph、MCP 与 Harness；第 6 天对提示词、检索和运行限制做固定问题集回归、性能检查及结项。配套 Word 补充讲稿位于 `output/courseware/AI工程补充/`。

## 2. 模块划分

`frontend -> FastAPI -> {auth, procurement, knowledge, agent, approvals, audit}`

`采购分析服务 -> LangGraph 分析图 -> LangChain 专业 Agent -> 授权证据工具 / ChatOllama`

`审批服务 -> LangGraph 审批图 -> interrupt / Command -> 后端校验后的人工决定`

`受限工具执行入口 -> Mini Agent Harness -> Tool Registry -> 本地只读工具 / MCP Client`

`需求提取 -> LLM adapter -> Ollama / Mock`；提示词与输出契约作用于模型调用和专业 Agent，不是独立运行服务。

`RAG -> text extraction -> chunk -> embedding adapter -> Chroma`

`Tool Registry -> local DB tools | MCP tools`；所有工具调用经过参数验证、授权、审计。

**职责边界**：
- LLM：语言理解、草稿提取、建议撰写、选择允许的只读工具。
- RAG：检索企业制度，返回来源和置信信息；不直接写业务数据库。
- Tool Calling：模型通过声明的工具 schema 请求工具；后端校验并执行。
- MCP：为库存、供应商等工具提供标准化暴露与消费方式；不绕过权限层。
- LangGraph：保存状态、条件分支、人工审批暂停/恢复。
- LangChain：构建专业 Agent 的模型与只读证据工具循环、结构化输出。
- 提示词工程：组织角色、任务、事实、证据与输出格式；模型输出继续接受代码校验。
- Agent Workflow：围绕采购业务的确定性步骤和必要的模型节点。
- Agent Harness：受限工具执行入口的权限、限制、日志、重试与超时；它是一组工程能力，当前自研组件不自动覆盖所有 Agent 或工作流。

## 3. 推荐目录

```text
enterprise-ai-agent-hub/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/v1/{auth,chat,procurements,approvals,knowledge,inventory,suppliers,runs}.py
│   │   ├── core/{config,security,permissions,errors,logging}.py
│   │   ├── db/{base,session,models,seed}.py
│   │   ├── schemas/
│   │   ├── services/{procurement,approval,inventory,supplier}.py
│   │   ├── llm/{base,mock,openai_compatible}.py
│   │   ├── rag/{loader,chunker,embedding,retriever,indexer}.py
│   │   ├── agent/{graph,state,nodes,tools}.py
│   │   ├── harness/{runner,policy,limits,trace}.py
│   │   └── mcp/{server,client,registry}.py
│   ├── alembic/
│   ├── tests/{unit,integration,e2e}/
│   ├── pyproject.toml
│   └── Dockerfile
├── frontend/
├── sample_data/{policies,seed}/
├── docs/
├── .env.example
├── compose.yaml
└── README.md
```

## 4. 数据模型（建议表）

统一使用 UUID 主键（或显式采用 bigint，项目中只能选择一种）。时间戳均为 UTC，展示时本地化。金额 `NUMERIC(14,2)`，Python 使用 `Decimal`。

| 表 | 核心字段 | 约束 |
|---|---|---|
| users | id, username, password_hash, role, department_id, is_active, created_at | username 唯一 |
| departments | id, name | name 唯一 |
| inventory_items | id, sku, category, model, available_qty, unit_price, updated_at | sku 唯一，库存非负 |
| suppliers | id, name, is_active, created_at | name 非空 |
| supplier_quotes | id, supplier_id, inventory_item_id, unit_price, currency, quoted_at | price > 0 |
| purchase_requests | id, requester_id, title, category, quantity, unit_price_limit, total_budget, status, version, created_at, updated_at | quantity > 0；status 枚举 |
| purchase_candidates | id, request_id, item_id, supplier_id, quantity, unit_price, total_price | total_price 由服务端计算 |
| approval_rules | id, threshold_min, threshold_max, stage, approver_role, is_active | 区间与阶段须合法 |
| approval_tasks | id, request_id, stage, assignee_id, status, decision_comment, decided_at | 同一阶段同一审批任务防重复 |
| knowledge_documents | id, filename, sha256, storage_path, status, uploaded_by, created_at | hash 防重复活跃索引 |
| knowledge_chunks | id, document_id, chunk_index, content, page_number, vector_id | document_id+chunk_index 唯一 |
| agent_runs | id, user_id, request_id, status, started_at, finished_at, error_code, graph_thread_id | run_id 唯一 |
| agent_steps | id, run_id, step_index, node_name, tool_name, duration_ms, status, input_summary, output_summary, error_code | 可排序 |
| audit_events | id, actor_id, resource_type, resource_id, action, old_value, new_value, created_at | 不可静默修改 |

建议在 `purchase_requests` 中另存结构化 `requirements_json`（用途、优先级等），数据库层校验基本结构，应用层做完整 schema 校验。

## 5. REST API 规范

统一前缀 `/api/v1`，成功响应直接返回资源对象；错误格式：

```json
{"error":{"code":"FORBIDDEN","message":"无权操作此资源","request_id":"..."}}
```

| Method | Path | 用途/权限 |
|---|---|---|
| POST | /auth/login | 登录，返回 JWT |
| GET | /auth/me | 当前用户 |
| POST | /chat/parse-intent | 提取采购草稿（需登录） |
| POST | /chat/runs | 启动 Agent run，返回 run_id |
| GET | /runs/{run_id} | 查看本人或管理员的运行状态 |
| GET | /runs/{run_id}/steps | 运行步骤 |
| POST | /procurements | 创建草稿 |
| GET | /procurements | 按权限分页查询 |
| GET | /procurements/{id} | 查看详情 |
| PATCH | /procurements/{id} | 仅修改本人 DRAFT |
| POST | /procurements/{id}/plan | 生成采购方案 |
| POST | /procurements/{id}/submit | 提交审批，幂等 |
| GET | /approvals/inbox | 待审批任务 |
| POST | /approvals/{task_id}/decision | APPROVE/REJECT，幂等键 |
| GET | /inventory | 库存查询 |
| GET | /suppliers/quotes | 供应商报价查询 |
| POST | /knowledge/documents/batch | 有库写权限的用户上传文件并排队索引 |
| GET | /knowledge/documents | ADMIN 列表 |
| DELETE | /knowledge/documents/{id} | ADMIN 删除文档及向量 |
| POST | /knowledge/search | 权限范围内检索，带引用 |
| GET | /healthz | 存活检查 |
| GET | /readyz | 依赖就绪检查 |

分页参数：`page>=1`、`page_size=1..100`；列表响应 `{items,total,page,page_size}`。所有写接口必须验证身份；敏感写接口接受 `Idempotency-Key`。

## 6. LLM / Embedding 适配器

```python
class LLMProvider(Protocol):
    async def extract_purchase_intent(self, text: str) -> PurchaseIntent: ...
    async def answer_with_context(self, question: str, contexts: list[str]) -> str: ...
    async def choose_tool(self, request: str, available_tools: list[dict]) -> ToolChoice | None: ...

class EmbeddingProvider(Protocol):
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    async def embed_query(self, text: str) -> list[float]: ...
```

- `MODEL_PROVIDER=mock|openai_compatible`，`EMBEDDING_PROVIDER=mock|remote`。
- Mock 必须对种子演示输入给出**可复现**输出；不能用随机向量配合向量搜索假装语义检索。Mock 检索可使用确定性关键词/TF-IDF 路径，明确标记 Mock；真实模式才验证 Embedding + Chroma。
- 真实 Embedding 模型改变维度时应重建对应 collection，不可混用。
- 模型返回结果必须 schema 校验；最多一次修复性重试，失败返回结构化错误。
- 不得把密钥、完整用户身份信息发送给模型。

## 7. RAG 设计

文档上传 -> MIME/扩展名/大小校验（默认 <= 10MB）-> 提取 -> 清洗 -> 按 500-800 字符切块、重叠 80-120 字符 -> 生成向量 -> 存 Chroma -> 存 chunk 元数据。

检索默认 top_k=5；按文档可见性过滤；回答附 `document_id, filename, page_number, chunk_id, excerpt`。对空结果或低相关度做拒答。PDF 扫描件 OCR 为扩展功能，MVP 先支持文本型 PDF。

## 8. LangGraph 工作流定义

```text
START
  -> parse_intent
  -> validate_intent
  -> retrieve_policy
  -> query_inventory_and_quotes
  -> build_plan
  -> deterministic_budget_check
  -> human_confirm_plan [interrupt]
  -> persist_and_submit
  -> resolve_approval_chain
  -> await_approval [interrupt]
     ├─ REJECT -> record_rejection -> END
     └─ APPROVE -> next_approval_or_finalize -> END
```

- `thread_id` 与业务 request_id 关联，checkpoint 使用持久化存储（PostgreSQL 或官方支持的持久化 saver），不能只用进程内 MemorySaver 作为交付版。
- Graph state 建议包含 `run_id, request_id, user_id, intent, policy_sources, inventory_results, quotes, plan, approval_stage, errors`。
- 只有经过 API 权限验证的审批动作才能恢复 `await_approval`；恢复时再次校验状态、版本号和操作者。
- **注意**：若业务先由用户手工确认草稿并创建 request，则 `human_confirm_plan` 可由 API 外部确认实现，不必在图中重复暂停；实现时选定一种路径并保持一致。

## 9. Tool Calling 与 MCP

至少提供 3 个只读工具：

```json
{"name":"inventory.search","input":{"category":"laptop","min_qty":10},"output":{"items":[]}}
{"name":"supplier.quote","input":{"item_id":"uuid","quantity":10},"output":{"quotes":[]}}
{"name":"policy.search","input":{"query":"笔记本审批额度"},"output":{"citations":[]}}
```

- 本地 Tool Registry 实现输入 schema、输出 schema、调用权限、超时和审计。
- MCP Server 暴露 `inventory_search`、`supplier_quote`（至少两个工具），Client 能发现并调用；Agent 通过统一工具接口使用 MCP。
- MCP 工具名称与内部业务服务映射明确；**禁止**绕过业务服务直接执行任意 SQL、shell、文件系统写操作。
- MCP Server 的访问必须受控，演示环境优先本地 stdio；如改 HTTP 必须补充鉴权与网络边界。

## 10. Mini Agent Harness

当前入口为 `AgentRunner.run(session, user, calls, *, allowed_tools, max_steps, total_timeout_seconds)`，接收已经规划好的只读工具调用列表，不是自主 LLM 规划器：
1. 生成 run_id、保存执行元数据。
2. 校验本次运行白名单、用户角色、数据库工具策略与每工具调用配额；Registry 再做参数与权限校验。
3. 默认限制最大步数 12、最大总时长 90s；单工具定义默认超时 5s，可按工具配置。实际值以 `core/config.py` 和工具定义为准。
4. 记录每次工具调用的耗时、结果、错误和摘要。
5. 只对允许的只读工具错误执行有限重试，默认最多尝试 2 次且消耗步骤预算；当前 Registry 拒绝带副作用的工具。
6. 任务异常时写入失败状态，不吞异常；支持查询运行结果。
7. 日志按敏感键和令牌格式脱敏；提示词侧把外部文档、工具返回视为数据，不能代替本层代码校验。
8. 高风险动作（审批、下单、支付、删除）不可交给自主 Agent 自动执行。

Harness 的有限重试与 LangGraph 的检查点恢复分别由不同组件实现；不得将当前 Harness 描述为任意任务自动恢复器。

## 11. 审批业务与事务安全

- 审批链由 `approval_rules` 生成，金额来自数据库中的候选明细总和。
- `approval_tasks` 决策使用事务、乐观锁版本号、幂等键。
- 审批人必须与当前 task assignee 匹配；禁止自审。
- 同一 task 的重复相同决策可返回既有结果；冲突决策返回 409。
- 写入审批决定与业务状态时需考虑 graph checkpoint 的最终一致性：先持久化业务事件，再可靠恢复图；恢复失败允许安全重放且不重复审批。

## 12. 安全与可观测性

- JWT access token；密码 Argon2/bcrypt；角色鉴权；上传文件大小/类型检查；SQLAlchemy 参数化查询。
- 环境变量管理密钥；日志脱敏；不把完整文档或用户敏感数据写入 traces。
- 每个 API request_id、agent run_id、graph thread_id 关联追踪。
- 结构化日志 JSON；API 错误码稳定；前端提示友好。
- 最低测试：鉴权、权限越权、自审、金额计算、审批状态机、幂等、Mock RAG、MCP 调用、Harness 超时/步数上限。


## V1.1 实施优先级与契约
如本文件的示意接口、表结构与专项规范不一致，以 `API_SPEC.md`、`DATABASE_DESIGN.md`、`AGENT_WORKFLOW.md` 为准；涉及安全业务不变量以 PRD 为准。用户角色支持多角色与 TECH_ADMIN；知识库 ACL 和 SSE 事件必须按专项文档实现。前端只参考用户截图的视觉语言，不复制截图中的业务内容。
