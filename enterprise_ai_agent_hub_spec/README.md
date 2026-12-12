# Enterprise AI Agent Hub 需求包

当前项目以 [V2.1 业务需求规格说明书（Word）](docs/智能采购平台需求规格说明书_V2.1.docx)和 [V2.1 需求与重建规范（Markdown）](docs/CURRENT_REQUIREMENTS.md)为入口。Markdown 首节提供可直接交给开发 Agent 的任务说明，及独立启动、测试和验收步骤。

平台覆盖企业采购与办公协同，以 LLM、Embedding、RAG、Tool Calling、LangGraph、MCP 和 Harness 支撑可追溯的业务流程。可使用演练数据验证全流程，也支持授权资料及有出处的公开市场标价。履约在本地模拟环境中执行。

## 如何阅读

以下文档保留 V1.1 阶段基线与专项设计，阅读时按 V2.1 当前业务规则核对。

1. `docs/PRD.md`：产品目标、用户故事、权限、状态与业务不变量。
2. `docs/FRONTEND_PRD.md`：完整页面清单、字段、操作、角色、状态、异常与路由。
3. `docs/UI_DESIGN_SPEC.md`：仅借鉴用户参考截图的**视觉风格**，不复制截图中的业务、内容或布局。
4. `docs/ARCHITECTURE.md`：总体技术方案；`docs/DATABASE_DESIGN.md`：实体和数据库约束。
5. `docs/API_SPEC.md`：HTTP 接口契约、分页、错误、SSE；`docs/AGENT_WORKFLOW.md`：编排与恢复。
6. `docs/ACCEPTANCE_CRITERIA.md`：功能与安全验收矩阵。
7. `docs/IMPLEMENTATION_PLAN.md` 与 `docs/phases/M0.md`～`M6.md`：Codex 阶段开发任务。
8. 根目录 `AGENTS.md`：Codex 自动识别“开始 M1 阶段任务”等命令。
9. `docs/AI_AGENT_PIPELINE_GUIDE.md`：按真实源码调用链理解 LLM、RAG、Workflow、Harness、MCP 与 Memory。

## 文档优先级

V2.1 规定当前业务行为和验收口径，仓库接口与迁移提供工程契约。涉及早期阶段设计的差异应在实现和验收记录中说明。

## 使用方法

将 [重建规范](docs/CURRENT_REQUIREMENTS.md)交给开发 Agent，在独立目录实施并按规范运行 Mock 验收。本仓库的 `backend/`、`frontend/` 和 `compose.yaml` 位于需求包外一层。复用旧阶段任务时可查阅 [阶段开发约定](AGENTS.md)。

## 范围说明
- P0：认证、AI 对话/意图、知识库、采购申请、审批闭环、基本追踪。
- P1：Workflow 节点可视化、MCP 工具测试、Harness 诊断与控制。
- P2：高级报表、个性化与非核心增强，不阻塞 V1.0 核心交付。
- 教学：可先 Mock，再切换真实模型；不以 Dify/Coze 作为核心运行依赖。
