# Enterprise AI Agent Hub

课堂与源码阅读入口：[当前实现技术架构图](enterprise_ai_agent_hub_spec/docs/ARCHITECTURE.md#当前实现技术架构图2026-12-07)（含讲解顺序、部署边界与源码对照）；[Mermaid 源文件](enterprise_ai_agent_hub_spec/docs/diagrams/technical-architecture.mmd)。

当前需求见[业务需求规格说明书 V2.1（Word）](enterprise_ai_agent_hub_spec/docs/智能采购平台需求规格说明书_V2.1.docx)。使用其他开发 Agent 独立实现时，请采用[需求与重建规范 V2.1（Markdown）](enterprise_ai_agent_hub_spec/docs/CURRENT_REQUIREMENTS.md)。

**组直接授权与菜单委派（2026-11-25）**：用户加入组继承该组直接权限，个人可再获得额外授权；菜单由有效权限决定。超管可以给管理员或指定普通用户授予菜单查看、新建、修改、删除能力。新组直接勾权限，无需创建角色；旧角色仅兼容保留。[用户组配置](http://127.0.0.1:5173/admin/access/groups) · [最新权限指南](enterprise_ai_agent_hub_spec/docs/ACCESS_MANAGEMENT.md)。

**统一权限管理（2026-11-25）**：复用账号并新增角色、权限、用户组、菜单及委派关系；提供用户/角色/组/菜单管理、管理员范围配置和本人权限来源查询。系统管理身份与业务角色分开，退组或停用后旧令牌立即按新权限校验。入口 [用户管理](http://127.0.0.1:5173/admin/access/users)，超管可配置全部管理项。规则、迁移及参考文档的未覆盖范围见 [权限管理指南](enterprise_ai_agent_hub_spec/docs/ACCESS_MANAGEMENT.md)。

Enterprise AI Agent Hub 是一个分阶段实施的企业级 AI 智能采购与办公协同教学项目。

**供应商筛选与报价**。报告全量扫描所选知识库，按采购条件筛选及排序，最多给出三家正式入围和三家备选。获授权的采购员可核对档案、登记报价，报批时校验有效报价与执行条件。[业务规则](enterprise_ai_agent_hub_spec/docs/CURRENT_REQUIREMENTS.md#3-知识库与供应商筛选)

**独立采购流程演练（2026-11-24）**：提供8份虚构知识库文件、测试库存和四家DEMO报价，
独立环境可验证需求确认、分析、两级审批与模拟履约；入口及启动说明见 [TEST测试包](examples/procurement_flow_test_20261124/README.md)。

**当前软件版本 0.8.0（2026-11-20）**：新增本地 Ollama 模型、五种可选切分方式、批量上传、
持久化后台索引队列、多进程 PDF 解析、分批并发向量化、缓存复用及 SSE 实时入库进度。
配置、接口、性能实测及迁移说明见 [知识库入库指南](enterprise_ai_agent_hub_spec/docs/KNOWLEDGE_INGESTION.md)。

**2026-11-21 采购多 Agent 扩展**：LangChain 专业 Agent 与 LangGraph 分析图已串联
需求分析、供应商背景调查、价格分析、风险评估和报告生成；默认全部使用本地 Ollama。
员工确认需求后自动分析，核对报告后随申请提交审批；支持实时阶段、版本校验、报告下载及审批报告快照。

指定审批人可通过自己的审批任务查看、下载随申请提交的报告快照，无需另行获取报告引用知识库的权限。任务报告下载入口为 `GET /api/v1/approvals/tasks/{task_id}/report`，始终返回提交时冻结的版本；原知识库、原始文件及其他分析版本仍独立校验权限，不因审批任务而开放。

提交后系统通知首级审批人。每一级决定通知申请人，消息包含申请编号、标题、审批人和结果。中间级通过后通知下一级审批人，末级通过后通知并抄送获授权采购人员。通知与审批流转在同一事务中保存，重复请求不会重复投递。审批通知迁移 `20261208_0026` 在 API 启动时执行。
操作、接口与边界见 [采购分析指南](enterprise_ai_agent_hub_spec/docs/PROCUREMENT_ANALYSIS.md)。

**联网扩展**：供应商公开背景检索与实际商品页市场标价已接入，模型保持本地 Ollama。
真实报价保留来源、币种、时间与交易条件，联网分析不回退示例报价；操作和配置见
[联网调查与真实报价](enterprise_ai_agent_hub_spec/docs/ONLINE_RESEARCH.md)。登录密码框支持小眼睛显示/隐藏。

**知识库目录扩展（2026-11-21，2026-11-24 权限修订）**：员工可创建个人知识库与自己的多级分类，资料通过管理员审核后进入公共目录。
个人分类由本人自行新增、修改；公共分类仅限管理员、超级管理员或明确授权的人员维护。
授权入口为“账号与安全 → 公共分类管理人员”，撤销公共分类授权不影响个人分类管理。
分类支持二次确认删除，知识库自动归入上级分类或“通用资料”，子分类上移，原文与索引保留。
采购助手新会话展示问候和一级分类，支持按分类多选知识库、全选和全不选，所选范围保存至会话并用于后续采购分析。

询问“我的采购申请进度到哪了？”会查询当前账号的所有申请（含其他会话和手动创建的申请，分页显示）。选择并确认后，小采展示业务状态、审批节点、审批人及意见；仅对当前待审批节点提供站内信预览，由用户选择“确认发送站内信”或“暂不通知”。审批人可从页面右上角“站内信”进入收件箱并打开审批任务。发送前重新校验审批状态，重复提交同一次发送不会重复投递。此功能新增迁移 `20261130_0022`，启动 API 时自动执行。

进度查询的选择卡仅可提交一次：成功后保存已选记录并显示只读摘要，刷新页面、重进会话和重复请求均不能重新选择或提交。再次查询须重新发送查询请求，由新的选择卡开始。迁移 `20261130_0024` 同步锁定已有查询结果对应的历史选择卡，保留首次提交的选择记录。

采购申请列表提供单条删除、跨页批量删除（最多 100 条）、编辑、撤销与申请作废。操作仅对申请人本人开放，后台校验状态及版本；批量删除先校验整批，任一记录不符则整批不执行，删除采用 `is_delete` 并保留审计及历史记录。

| 申请状态 | 申请人可执行的操作 |
| --- | --- |
| 草稿 | 编辑、分析并提交审批、删除 |
| 审批中 | 撤销申请，停止未完成的审批任务 |
| 已取消、已驳回 | 转回草稿编辑，重新分析并提交审批；也可删除 |
| 已批准 | 申请作废，提交直属上级（旧记录可沿用原一级审批领导）审批 |
| 作废待审批 | 等待上级处理，暂停编辑、删除和履约 |
| 已作废、已关闭 | 删除；如有新需求则新建申请 |

上级同意作废后申请变为 `VOIDED`，拒绝则恢复 `APPROVED`，结果自动通知申请人。已下单、已收货不能发起本作废流程。每次重新报批或作废都有独立工作流及任务，历史提交内容和报告保持原版本，旧任务不能审批新版本。迁移 `20261130_0025` 为此扩展状态、工作流关联及快照；API 启动时自动执行。
操作、权限及验收见 [个人知识库与公开审批](enterprise_ai_agent_hub_spec/docs/KNOWLEDGE_CATALOG.md)。

**知识库归属与治理**：我的知识库仅展示本人创建的资料，可按私人、已共享、公开审核中筛选；
“全部”汇总有权访问的资料。自己个人分类旁的“＋”可直接新建子类别；公共分类的编辑入口按授权显示。已公开知识库的撤回、
知识库或文档删除均需同部门领导审批；待审期间保持原状，曾公开的资料撤回后删除仍需审批。

当前仓库完成
[V1.1 实施计划](enterprise_ai_agent_hub_spec/docs/IMPLEMENTATION_PLAN.md)的
**M0：工程骨架与本地环境**、**M1：身份、会话与 LLM 意图解析**和
**M2：企业知识库与 RAG**、**M3：采购业务与 Tool Calling**、
**M4：LangGraph 工作流与人工审批**、**M5：MCP 与 Mini Agent Harness**和
**M6：全链路验收与交付**。

需求入口位于 [`enterprise_ai_agent_hub_spec/README.md`](enterprise_ai_agent_hub_spec/README.md)，
阶段验收状态记录在
[`docs/PHASE_STATUS.md`](enterprise_ai_agent_hub_spec/docs/PHASE_STATUS.md)。
LLM、RAG、Agent Workflow、MCP、Harness 与 Memory 的实际串联方式见
[`AI Agent 全链路源码导读`](enterprise_ai_agent_hub_spec/docs/AI_AGENT_PIPELINE_GUIDE.md)。

## 当前能力

- Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2 和 Alembic
- PostgreSQL 16 与 Docker Compose
- Vue 3、Vite 和 TypeScript 状态工作台
- 默认本地 Ollama 对话模型与 Embedding，无需云端 API Key；自动化测试显式使用 Mock
- `/healthz` 存活检查、`/readyz` PostgreSQL 就绪检查和 OpenAPI 文档
- Pytest、Ruff、ESLint、Vue TSC 和前端构建命令
- Argon2 密码哈希、JWT 登录、多角色 RBAC 与管理员用户 API
- PostgreSQL 会话/消息持久化和会话所有权隔离
- 可复现 Mock LLM 与 OpenAI-compatible 意图解析适配器
- 严格的 `PurchaseIntent`、缺字段追问和服务端确认状态
- Vue 登录、工作台、采购助手和可编辑结构化意图卡
- 知识库 ACL、PDF/TXT/MD 上传校验、SHA-256 去重、解析和分块
- 本地 Ollama Embedding、按模型隔离的持久化 Chroma 检索和真实来源引用
- 知识库文档列表、详情、上传、重建索引、删除及检索测试页面
- 点击文档展开目录或原文主题摘录，点击主题带入右侧检索问题框
- 引用定位原文件：PDF按物理页预览，TXT/Markdown按原文段落高亮，原文件读取保留权限校验
- 库存、供应商、DEMO 报价、采购草稿和候选方案数据模型及 API
- 服务端 `Decimal` 金额计算、草稿版本冲突检查和资源所有权隔离
- 只读 Tool Registry：`inventory.search`、`supplier.quote`、`policy.search`
- 采购列表、新建、详情/编辑、方案生成、库存和供应商报价页面
- 数据库金额规则、一至多级顺序审批、禁止自审和驳回理由校验
- LangGraph `interrupt`/`Command(resume=...)` 与 PostgreSQL 持久化 checkpoint
- 提交、取消和审批决策幂等；行锁保护并发决策；只追加审计事件
- 我的审批、审批详情、申请审批进度和管理员审批规则页面
- 独立本地 stdio MCP Server/Client、服务端身份校验和工具发现
- 经 MCP 查询演示库存与供应商报价，统一只读 Tool Registry
- Mini Agent Harness 白名单、步数/调用/总时长限制、只读有限重试与稳定错误码
- 持久化 run/step/SSE 事件追踪、敏感参数脱敏和 Last-Event-ID 续读
- Workflow 节点图、MCP 工具中心和 Harness 运行中心
- `APPROVED → ORDERED → RECEIVED → CLOSED` 模拟采购履约状态机
- 履约角色隔离、版本冲突、幂等重放和只追加审计
- AC-01～AC-20 验收矩阵、操作手册、演示脚本及安全/性能冒烟
- 带 request ID、路由、状态、耗时和角色的脱敏 JSON 应用日志

项目不会连接真实采购平台、支付系统或生产 ERP，也不提供任意 Shell、SQL 或文件写入工具。
`ORDERED/RECEIVED/CLOSED` 仅代表本地 DEMO 状态。

## 环境要求

- Docker Desktop 或兼容的 Docker Engine，支持 Docker Compose
- 可选本地开发：Python 3.12、Node.js 22、npm 10+

## 使用 Docker Compose 启动

先在宿主机准备本地 Ollama 服务和模型，无需云端 API Key：

```bash
ollama pull qwen2.5:7b
ollama pull bge-m3:latest
ollama serve  # Ollama 应用已运行时无需重复执行
```

默认配置无需创建 `.env`。容器通过 `host.docker.internal:11434` 访问宿主机 Ollama：

```bash
docker compose up --build
```

如果宿主机的 PostgreSQL 已占用 5432，可只覆盖对外端口，不影响容器内连接：

```bash
POSTGRES_PORT=55432 docker compose up --build
```

服务地址：

- 前端工作台：<http://localhost:5173>
- API：<http://localhost:8000>
- OpenAPI：<http://localhost:8000/docs>
- PostgreSQL：默认 `localhost:5432`；使用上面的端口覆盖时为 `localhost:55432`

检查服务：

```bash
curl http://localhost:8000/healthz
curl http://localhost:8000/readyz
docker compose ps
```

停止服务但保留 PostgreSQL、上传文档和 Chroma 数据卷：

```bash
docker compose down
```

不要使用 `docker compose down -v`，除非明确希望删除本地 PostgreSQL、上传文档和
Chroma 索引数据。

## 环境变量

复制示例配置仅用于覆盖默认值：

```bash
cp .env.example .env
```

默认值为 `MODEL_PROVIDER=ollama` 和 `EMBEDDING_PROVIDER=ollama`。对话模型默认为
`qwen2.5:7b`，向量模型默认为 `bge-m3:latest`，均由本地 Ollama 部署。
主机开发使用 `OLLAMA_BASE_URL=http://localhost:11434`；容器使用
`COMPOSE_OLLAMA_BASE_URL=http://host.docker.internal:11434`，两个地址独立配置。
模型不可用时明确报错，不自动降级到 Mock 或云端服务。切换向量模型后需要重建已有文档索引；
系统按模型隔离 Chroma collection，避免混合向量空间。Mock 仅用于自动化测试。
`DATABASE_URL` 用于本地 Python/Conda，`COMPOSE_DATABASE_URL` 用于 API 容器，
避免容器误将 `localhost` 当作 PostgreSQL 服务。LangGraph 官方 PostgreSQL saver 使用
psycopg 连接，因此分别使用 `CHECKPOINT_DATABASE_URL` 和
`COMPOSE_CHECKPOINT_DATABASE_URL`，URL 不含 `+asyncpg`。

`.env` 已被 Git 忽略。不得提交 API Key、密码或其他真实密钥。

## 数据库迁移与初始化

API 容器启动时执行：

```bash
alembic upgrade head
```

M1 迁移新增部门、用户、多角色、会话和消息表；M2 迁移新增知识库、ACL、文档和分块
表；M3 迁移新增库存、供应商、报价、采购申请和候选方案表；M4 迁移新增审批规则、任务、
不可变决策、工作流运行/步骤、审计、幂等和恢复事件表；M5 迁移新增 MCP 服务、工具策略
和持久化运行事件，并扩展运行限额与步骤结束时间。LangGraph saver 自主管理四张
`checkpoint_*` 表，Alembic 明确忽略这些第三方表。启动脚本在非生产环境执行幂等演示
seed；它只补充缺失记录，不清空或覆盖已有用户。生产环境必须设置
`SEED_DEMO_DATA=false` 并替换 `JWT_SECRET_KEY`。
进入后端目录后可手动检查迁移：

```bash
cd backend
alembic current
alembic upgrade head
```

## 本地后端开发

以下命令要求 Python 3.12 和一个可访问的 PostgreSQL：

使用已有的 Conda 环境：

```bash
conda activate proc_ai_workspace
python --version
python -m pip install -r requirements.txt
export DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/enterprise_ai_agent_hub
export CHECKPOINT_DATABASE_URL=postgresql://app:app@localhost:5432/enterprise_ai_agent_hub
cd backend
alembic upgrade head
uvicorn app.main:app --reload --no-access-log
```

## 本地演示账号

登录页已提供“记住账号密码”和“忘记密码”。勾选后记住用户名，并通过 HttpOnly Cookie
保持登录最长30天，应用不保存明文密码。当前账号未绑定邮箱或手机，密码找回采用管理员独立核验身份后
签发15分钟有效的一次性重置码；详情及迁移 `20261124_0015` 见 [账号安全与分类权限](enterprise_ai_agent_hub_spec/docs/ACCOUNT_SECURITY.md)。

以下账号由本地 seed 命令创建，仅用于 Mock 演示：

| 用户名 | 初始密码 | 部门 | 角色与用途 |
|---|---|---|---|
| `employee` | `DemoPass123!` | 研发部 | EMPLOYEE，普通员工采购对话 |
| `manager` | `DemoPass123!` | 研发部 | EMPLOYEE、APPROVER，部门一级审批 |
| `approver` | `DemoPass123!` | 财务部 | EMPLOYEE、APPROVER，财务二级审批 |
| `procurement` | `DemoPass123!` | 采购部 | EMPLOYEE、PROCUREMENT，后续采购执行演示 |
| `admin` | `DemoPass123!` | 信息技术部 | EMPLOYEE、ADMIN，业务管理接口验收 |
| `superadmin` | `DemoPass123!` | 信息技术部 | 受保护超级管理员身份，管理用户、组、权限和菜单；网页不能授予超级管理员身份 |
| `techadmin` | `DemoPass123!` | 信息技术部 | TECH_ADMIN，技术运维权限隔离验收 |

- 前端登录页：<http://localhost:5173/login>
- 登录接口：`POST /api/v1/auth/login`
- 首次体验建议使用 `employee`。

权限配置请使用 `superadmin` 登录；`admin` 是普通管理员，其可用权限和可转授权范围须单独配置。旧角色已迁入用户组，个人额外权限在用户详情中维护，详见[权限管理指南](enterprise_ai_agent_hub_spec/docs/ACCESS_MANAGEMENT.md)。

这些是公开的本地演示凭据。生产环境禁止启用 `SEED_DEMO_DATA`，也不得沿用上述密码。

本地 PostgreSQL 演示连接默认使用与 Compose 一致的公开开发凭据：数据库
`enterprise_ai_agent_hub`、用户 `app`、密码 `app`。使用本仓库 `.env` 的 55432 端口时可登录：

```bash
psql -h localhost -p 55432 -U app -d enterprise_ai_agent_hub
# Password: app
```

## M2 知识库演示

管理员现在可以在知识库页面直接创建知识库，并在上传时选择递归、固定、重叠、段落或语义切分。
支持每批最多 20 个文件，单文件 20 MiB、单批 100 MiB；后台处理并显示逐文档进度与耗时。
上传或重建后，列表与详情通过 SSE 显示阶段、已处理片段数和已用时间；断线自动重连并以轮询兜底。
关闭页面不会取消后台索引，重新进入即可读取最新进度。SSE 改善等待反馈，不改变模型计算耗时。

Seed 会创建“企业采购制度”知识库，并向 `EMPLOYEE` 角色授予只读权限。管理员负责上传、
重建和删除，普通员工只能查看和检索。示例文件位于：

```text
enterprise_ai_agent_hub_spec/sample_data/policies/采购管理制度.md
```

演示步骤：

1. 使用 `admin / DemoPass123!` 登录，在“企业知识库”中上传示例制度。
2. 使用 `employee / DemoPass123!` 登录，检索“笔记本超过一万元需要几级审批？”。
3. 结果应返回真实文件名、片段、页码和分数；无关问题应显示“当前知识库未检索到足够依据”。

当前支持 PDF、UTF-8 TXT 和 Markdown，单件默认最大 20 MiB。扫描 PDF 在后台自动尝试本地 OCR，可在文档详情逐页核对并重建索引。上传内容和向量分别保存在 `knowledge_uploads`、`chroma_data` 卷。 [扫描 PDF 入库与校准](enterprise_ai_agent_hub_spec/docs/CURRENT_REQUIREMENTS.md#扫描-pdf-入库)

## M3 采购与工具演示

以下 M3/M4 为历史离线演示步骤；当前默认联网模式需要先登记真实供应商及有效真实报价，见上述联网指南。
仅在显式设置 `WEB_RESEARCH_ENABLED=false` 的本地演示模式中使用 DEMO 候选；当前统一工作区已采用此模式。
Seed 会幂等创建 3 个库存商品、2 个 DEMO 供应商和 4 条 DEMO 报价。演示数据只用于
本地验收，不代表实时库存或市场价格：

- `employee`：创建、编辑本人采购草稿并生成候选方案；确认对话意图后也会创建草稿。
- `procurement`：查看和维护供应商与 DEMO 报价。
- `admin`：查看全部采购草稿并维护库存、供应商与报价。
- `techadmin`：不自动获得业务工具或供应商数据权限，用于验证职责隔离。

推荐流程：

1. 使用 `employee / DemoPass123!` 登录，打开“采购申请”并新建 10 台、单价上限
   6000 元的笔记本草稿；服务端应返回总预算 `60000.00`。
2. 在详情页生成候选方案，查看库存、DEMO 报价、风险标记、只读工具轨迹和制度引用。
3. 使用 `procurement / DemoPass123!` 登录“供应商报价”，查看或补充本地 DEMO 报价。

工具输入先经过 Pydantic schema 校验，再检查角色白名单和超时；M3 注册表只接受只读工具。
采购金额由后端 PostgreSQL `NUMERIC(14,2)` 与 Python `Decimal` 计算，前端只负责展示。

## M4 审批工作流演示

Seed 会创建以下确定性金额规则：总预算不超过 `10000.00` 元时由申请人所在部门负责人
一级审批；超过 `10000.00` 元时依次经过部门负责人和财务审批。审批人必须是启用状态的
`APPROVER`，申请人永远不会被分配为自己的审批人。

推荐流程：

1. 使用 `employee / DemoPass123!` 创建 10 台笔记本草稿并生成候选方案；打开提交确认框，
   检查审批链为 `manager -> approver` 后提交。
2. 使用 `manager / DemoPass123!` 打开“我的审批”批准第一级。采购状态仍应为
   `PENDING_APPROVAL`，LangGraph 从 PostgreSQL checkpoint 恢复后等待第二级。
3. 使用 `approver / DemoPass123!` 批准第二级；申请最终变为 `APPROVED`。审批详情和采购
   详情显示处理人、意见、工作流 run/thread 标识及审计事件。
4. 使用 `admin / DemoPass123!` 打开“审批规则”查看或配置金额规则。停用必要规则会让新
   提交在服务端明确失败，不会绕过规则自动批准。

低于等于一万元的申请只有一级；驳回必须输入至少 5 个字符。提交、取消和决策 API 都要求
UUID 格式的 `Idempotency-Key`。同一键、同一请求安全重放；同一键用于不同负载返回 409。
审批决定先在业务事务中持久化，再通过可重放恢复事件推进 LangGraph。

## M5 MCP 与 Harness 演示

MCP Server 是由 API 通过 stdio 启动的独立 Python 子进程，注册名为
`enterprise-ai-agent-hub-mcp`。它只暴露 `inventory_search` 和 `supplier_quote`，查询本地
PostgreSQL 演示数据；不需要 LLM API Key，也不提供任意 SQL、Shell 或文件系统写入能力。

推荐流程：

1. 使用 `techadmin / DemoPass123!` 登录，打开“MCP 工具中心”，确认 Server 为
   `HEALTHY`、传输类型为 `STDIO`，并可发现两个只读工具。
2. 选择 `mcp.inventory.search`，保留默认 JSON 参数执行测试；结果应标记
   `MCP_STDIO`，并返回 DEMO 库存及新的 Harness `run_id`。
3. 打开该 run，检查步骤、工具耗时、调用次数、重试、错误码和脱敏摘要；运行事件 API
   `GET /api/v1/agent-runs/{run_id}/events` 支持 `Last-Event-ID` 续读。
4. 打开“Workflow 运行”，选择 M4 审批 run，节点图应显示真实
   `resolve_approval_chain -> await_approval_stage_*` 路径及等待/完成状态。

默认限制为最大 12 步、总执行 90 秒、单工具 5 秒、只读工具最多 2 次尝试；关键失败码为
`STEP_LIMIT_EXCEEDED`、`TOOL_TIMEOUT`、`TOOL_NOT_ALLOWED` 和 `RUN_TIMEOUT`。工具策略保存在
`tool_policies`，拒绝优先；技术角色可观察和测试只读 MCP 工具，但不会因此获得审批权限。

也可在后端目录直接验证 MCP 握手与发现：

```bash
cd backend
python -m app.mcp.server
# Server 使用 stdio 协议，正常等待客户端 JSON-RPC 输入，不提供 HTTP 端口。
```

## M6 履约与交付演示

只有 `PROCUREMENT` 角色可以推进已批准申请，且必须严格按
`APPROVED → ORDERED → RECEIVED → CLOSED` 顺序执行。每次请求要求当前 `version` 和 UUID
格式的 `Idempotency-Key`；同键同负载返回原结果，同键不同负载返回 409。`ADMIN` 和
`TECH_ADMIN` 均不能代替采购人员执行履约。

推荐流程：

1. 按 M4 流程将 10 台笔记本申请审批到 `APPROVED`。
2. 使用 `procurement / DemoPass123!` 登录，在“采购申请与履约”中打开该申请。
3. 依次确认模拟下单、模拟收货和关闭；每一步都应增加版本并写入审计时间线。
4. 切回 `employee`，确认同一采购申请显示最终 `CLOSED` 状态。

完整材料：

- [系统使用与权限手册](enterprise_ai_agent_hub_spec/docs/USER_GUIDE.md)
- [操作手册](enterprise_ai_agent_hub_spec/docs/OPERATIONS_GUIDE.md)
- [演示脚本](enterprise_ai_agent_hub_spec/docs/DEMO_SCRIPT.md)
- [故障排查](enterprise_ai_agent_hub_spec/docs/TROUBLESHOOTING.md)
- [M6 验收报告](enterprise_ai_agent_hub_spec/docs/M6_ACCEPTANCE_REPORT.md)

真实服务启动后可执行只读安全与性能冒烟：

```bash
conda run -n proc_ai_workspace python scripts/m6_smoke.py \
  --base-url http://localhost:8000 --requests 40
```

也可以使用项目内虚拟环境：

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --no-access-log
```

运行质量检查：

```bash
cd backend
ruff check .
pytest
```

默认测试包含单元测试；PostgreSQL 集成测试使用本项目的 `55432` 验收数据库：

```bash
RUN_DB_TESTS=true \
DATABASE_URL=postgresql+asyncpg://app:app@localhost:55432/enterprise_ai_agent_hub \
pytest
```

## 本地前端开发

采购助手的历史会话支持逐条勾选、批量删除、前移/后移、首行/底部移动和服务端顺序保存。
操作与数据边界见 [会话记录管理](enterprise_ai_agent_hub_spec/docs/CHAT_HISTORY_MANAGEMENT.md)。

```bash
cd frontend
npm ci
npm run dev
```

Vite 开发服务器默认访问 `http://localhost:5173`，并将 `/api` 请求代理到
`http://localhost:8000`。质量检查：

```bash
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

## 目录

```text
.
├── backend/        # FastAPI、数据库、RAG、Chroma 适配和测试
├── frontend/       # Vue 3 状态工作台
├── scripts/        # 部署、安全和性能冒烟脚本
├── sample_data/    # 可审查的制度、库存与报价演示数据
├── enterprise_ai_agent_hub_spec/  # 权威需求文件
├── .env.example
└── compose.yaml
```

## M6 验收

```bash
docker compose config
POSTGRES_PORT=55432 docker compose up --build -d
curl --fail http://localhost:8000/healthz
curl --fail http://localhost:8000/readyz
POSTGRES_PORT=55432 docker compose exec api ruff check .
POSTGRES_PORT=55432 docker compose exec api alembic current
POSTGRES_PORT=55432 docker compose exec api alembic check
POSTGRES_PORT=55432 docker compose exec -e RUN_DB_TESTS=true api pytest
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend audit
```

M6 自动化在既有测试基础上覆盖员工发起、方案、两级审批、采购履约到关闭，以及未批准拒绝、
非法跳转、角色越权、版本冲突、幂等重放/冲突和 OpenAPI 契约。完整通过标准和实际结果见
M6 验收报告。

验收栈保持运行时可直接访问前端进行登录和意图确认。使用 `55432` 是为了避免与
宿主机已有 PostgreSQL 冲突；停止时执行 `POSTGRES_PORT=55432 docker compose down`，
不要添加 `-v`，以保留数据库卷。

采购分析生成期间，按钮旁和五阶段概览均显示当前阶段、联网活动、耗时及结论预览；
采用本地 Ollama 流式调用和认证 SSE，支持刷新续看，详见
[分析实时阶段与模型流](enterprise_ai_agent_hub_spec/docs/ANALYSIS_STREAMING.md)。


2026-11-25：旧角色已统一为组内权限组合，用户通过加入组继承；用户授权窗口仅维护个人额外权限。应用记录统一使用`is_delete`布尔字段逻辑删除，原资料、关联和审计保留。详见[权限与删除规则](enterprise_ai_agent_hub_spec/docs/ACCESS_MANAGEMENT.md)。

管理员委派遇到“角色的全部权限必须包含在范围内”时，查看[转授权配置、缺项解释和菜单/库存示例](enterprise_ai_agent_hub_spec/docs/ACCESS_MANAGEMENT.md#管理员委派怎么配置以及这条报错是什么意思)。管理员本人的可用权限和允许其转授的范围须分别配置。


## 完整采购演示数据（2026-11-25，已合并为单库）

当前只运行一套项目，页面http://127.0.0.1:5173，API http://127.0.0.1:8000，唯一业务库enterprise_ai_agent_hub。原工作数据和原演示数据已完整合并；5174、5175及18005停用。启动执行`docker compose up -d`即可，不需要另开Vite或Uvicorn进程。

demo_employee、demo_manager、demo_finance、demo_procurement及无关员工账号均在当前库，演示初始密码DemoPass123!。本地Ollama保持启用，已登记报价模式用于虚构资料演示。用户、知识原文、向量索引、审批检查点和审计均已合并；原主库记录保留，待审批及抄送阶段未推进。

详见[操作手册与账号表](enterprise_ai_agent_hub_spec/docs/PROCUREMENT_DEMO.md)。重复准备演示数据使用`python scripts/setup_procurement_demo.py`，要求local环境及显式PROCUREMENT_DEMO_ENABLED=true；不会创建第二个数据库。旧compose.procurement-test.yaml只是指向同一项目的兼容入口。
