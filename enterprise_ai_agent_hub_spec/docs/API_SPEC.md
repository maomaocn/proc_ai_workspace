# API 接口契约 V1.1

> 0.8.0（2026-11-20）更新：运行模型改为本地 Ollama，知识库新增批量后台入库及五种切分。
> 当前配置、API、迁移及性能实测以 [知识库入库指南](KNOWLEDGE_INGESTION.md) 为准；下文保留原阶段设计与操作记录。

> 2026-11-21：新增五 Agent 采购分析、SSE 与版本化报告；新提交必须携带报告，详见 [采购分析接口及指南](PROCUREMENT_ANALYSIS.md)。


## 1. 通用规则
前缀 `/api/v1`；JSON UTF-8；JWT Bearer；所有资源必须服务端鉴权及行级授权。分页 `page>=1&page_size=1..100`，返回 `{"items":[],"page":1,"page_size":20,"total":0}`。成功返回资源 JSON；错误统一 `{"error":{"code":"FORBIDDEN","message":"无权操作此资源","request_id":"uuid","details":{}}}`。时间 ISO8601 UTC；金额以**字符串**传输（如 `"6000.00"`），禁止 JS 浮点计算。写操作携带 `Idempotency-Key`（特别是提交、审批、状态变更）；服务端校验。`GET` 可安全重试，写操作不得盲目重试。

## 2. 核心接口矩阵
| Method | Endpoint | 权限 | 说明 |
|---|---|---|---|
| POST | `/auth/login` | 公共 | 用户名密码换 JWT |
| GET | `/auth/me` | 登录 | 当前用户及 roles |
| GET/POST | `/chat/sessions` | 登录 | 会话列表/新建 |
| GET/PATCH | `/chat/sessions/{id}` | 会话所有者 | 详情/改名/归档 |
| GET | `/chat/sessions/{id}/messages` | 会话所有者 | 消息分页 |
| GET | `/chat/sessions/{id}/procurements` | 会话所有者 | 关联采购单当前状态摘要，仅本人采购单 |
| POST | `/chat/parse-intent` | 登录 | 结构化意图提取；无需提交采购 |
| POST | `/chat/sessions/{id}/messages` | 会话所有者 | 发送消息，返回 run_id 与流地址 |
| GET | `/agent-runs/{run_id}/events` | 运行所有者/技术角色 | SSE 事件流 |
| GET | `/agent-runs/{run_id}` | 运行所有者/技术角色 | 运行摘要；普通员工字段脱敏 |
| GET/POST | `/knowledge/collections` | 授权库/ADMIN | 库列表/创建库及角色只读 ACL |
| GET | `/knowledge/collections/{collection_id}/events` | 库读权限 | 知识入库进度 SSE，可选 document_id |
| GET | `/knowledge/documents` | 库读权限 | 文档列表 |
| POST | `/knowledge/documents/batch` | 库写权限 | 单份或多份文档上传，保存后返回 202，索引在后台执行 |
| GET/DELETE | `/knowledge/documents/{id}` | 库权限 | 文档详情/删除 |
| POST | `/knowledge/documents/{id}/reindex` | 管理员 | 重建索引 |
| POST | `/knowledge/search` | 库读权限 | 检索与引用 |
| POST | `/procurements/{id}/analyses` | 申请人自己的草稿 | `{version}` 排队五阶段分析，202 |
| GET | `/procurements/{id}/analyses/latest` | 申请人/ADMIN；已提交报告的指定审批人/履约采购员 | 最新或已提交版本 |
| GET | `/procurements/{id}/analyses/events` | 同上 | 实时 analysis SSE 快照 |
| GET | `/procurements/{id}/analyses/{analysis_id}/report` | 同上，且具备引用知识库 READ | 下载 Markdown 报告 |
| GET/POST | `/procurements` | 登录 | 列表/创建草稿 |
| GET/PATCH | `/procurements/{id}` | 资源权限 | 详情/编辑草稿 |
| POST | `/procurements/{id}/plan` | 申请人草稿 | 只读工具生成候选方案与制度依据 |
| GET | `/procurements/{id}/approval-preview` | 申请人草稿 | 提交前解析确定性审批链 |
| POST | `/procurements/{id}/submit` | 申请人 | 提交审批 |
| POST | `/procurements/{id}/cancel` | 申请人 | 仅草稿取消 |
| GET | `/approvals/tasks` | APPROVER | 我的待办/历史 |
| GET | `/approvals/tasks/{id}` | 指派审批人 | 审批详情 |
| POST | `/approvals/tasks/{id}/decision` | 指派审批人 | 批准/驳回 |
| GET | `/inventory/items` | 登录 | 库存查询 |
| POST/PATCH | `/inventory/items[/{id}]` | ADMIN | 库存维护 |
| GET/POST | `/suppliers` | PROCUREMENT/ADMIN | 供应商列表/新增 |
| GET/POST | `/supplier-quotes` | PROCUREMENT/ADMIN | 报价列表/新增 |
| POST | `/procurements/{id}/fulfillment-transition` | PROCUREMENT | ORDERED/RECEIVED/CLOSED |
| GET | `/workflows/runs/{run_id}` | TECH_ADMIN/ADMIN | 节点执行图及状态 |
| GET | `/agent-runs` | TECH_ADMIN/ADMIN | Harness 运行列表 |
| GET | `/agent-runs/{run_id}/steps` | TECH_ADMIN/ADMIN | 脱敏步骤 |
| GET | `/mcp/servers` | TECH_ADMIN/ADMIN | 服务列表及健康 |
| GET | `/mcp/tools` | TECH_ADMIN/ADMIN | 工具 schema/权限 |
| POST | `/mcp/tools/{tool_id}/test` | TECH_ADMIN/ADMIN | 仅白名单只读工具 |
| GET/POST | `/admin/users` | ADMIN | 用户列表/创建 |
| GET/POST/PATCH | `/admin/approval-rules[/{id}]` | ADMIN | 审批规则列表/创建/更新 |

## 3. 关键请求响应示例
> M6 已实现工作流技术查询、持久化 SSE、MCP/Harness，以及确定性的模拟采购履约。

**意图解析** `POST /chat/parse-intent`：
```json
{"text":"采购10台笔记本，每台预算6000元以内","session_id":null}
```
响应（未填写字段用 null；`missing_fields` 用于追问）：
```json
{"intent":{"category":"笔记本电脑","item_description":"笔记本电脑","quantity":10,"unit_price_limit":"6000.00","total_budget":"60000.00","purpose":null,"priority":"NORMAL","notes":null},"missing_fields":["purpose"],"requires_confirmation":true,"source":"MOCK"}
```
**创建采购草稿** `POST /procurements`：
```json
{"title":"研发设备采购","category":"笔记本电脑","item_description":"办公笔记本","quantity":10,"unit_price_limit":"6000.00","total_budget":"60000.00","purpose":"研发办公","priority":"NORMAL","notes":""}
```
响应包含 `id`、`status:"DRAFT"`、`version:0`、`created_at`。

**生成采购方案** `POST /procurements/{id}/plan`：仅申请人自己的 `DRAFT` 可执行。
服务端依次调用 `inventory.search`、`policy.search` 和匹配商品的 `supplier.quote`，返回
`procurement.candidates`、`policy` 与只读 `tool_calls` 摘要。报价来源固定标识为 `DEMO`；
金额以两位小数字符串传输并由服务端 `Decimal` 计算。

**提交审批** `POST /procurements/{id}/submit`：Header `Idempotency-Key: <uuid>`；Body
`{"version":1}`。提交前可调用 `GET /procurements/{id}/approval-preview` 检查按金额解析的
审批级别和审批人。只有申请人自己的 `DRAFT`、版本匹配且至少有一个库存和预算均满足的
候选方案可提交。响应包含采购状态、版本、工作流运行和顺序审批任务。

**审批决策** `POST /approvals/tasks/{id}/decision`：Header `Idempotency-Key: <uuid>`；Body `{"action":"REJECT","comment":"预算依据不足"}`。`APPROVE` 可附评论，`REJECT` 必填 5~500 字。返回 `task_id`、`task_status`、`purchase_status`、`decision_id`、`workflow_run_id`。
**采购履约** `POST /procurements/{id}/fulfillment-transition`：仅 `PROCUREMENT`；Header
`Idempotency-Key: <uuid>`；Body `{"target_status":"ORDERED","version":3,"note":"模拟下单"}`。
只允许 `APPROVED→ORDERED→RECEIVED→CLOSED`，返回前后状态、递增版本、审计事件 ID 和
固定 `source:"DEMO"`；不执行真实外部下单、付款或 ERP 调用。
**MCP 只读测试** `POST /mcp/tools/{tool_id}/test`：TECH_ADMIN/ADMIN；Body
`{"arguments":{"category":"笔记本电脑","min_qty":1,"limit":5}}`。仅接受注册表中启用的只读
MCP 工具，响应包含 `run`、`output` 和 `source`；失败先持久化 run/step/error_code，再返回稳定错误。
**检索** `POST /knowledge/search`：`{"collection_id":"uuid","query":"笔记本审批要求","top_k":5}`；返回 `{"hits":[{"document_id":"uuid","filename":"采购制度.pdf","chunk_id":"uuid","page_number":2,"snippet":"...","score":0.82}],"answer":"根据《采购制度.pdf》第 2 页：...","source":"MOCK","has_sufficient_evidence":true}`。无命中时 `hits=[]`、`has_sufficient_evidence=false`，并明确回答“当前知识库未检索到足够依据”。score 仅为实际检索器返回的分数，不强制不同引擎间可比。

**文档上传** `POST /knowledge/documents/batch` 使用 multipart 字段 `collection_id` 与一个或多个 `files`。支持 PDF、TXT 和 Markdown，单文件默认最大 20 MiB。接口返回 `202` 和各文件的接收结果。库内相同 SHA-256 的有效文档会产生单文件 `STATE_CONFLICT`。已接收的文件由后台索引，索引失败时文档记录 `FAILED` 与 `error_code`。

### 聊天意图卡的当前采购状态（2026-11-21）

`GET /chat/sessions/{id}/procurements` 返回数组，每项仅有 `id/status/version/updated_at`。
只查询本会话已确认消息关联、且申请人为当前用户的采购单；不返回金额、备注或审批意见。
需先校验会话所有权；未登录 401、跨用户（包括 ADMIN）403、会话不存在 404。
消息 `CONFIRMED` 表示需求已确认，采购状态以业务表为准；该接口只读，不重提申请或审批。

## 4. SSE 事件契约
`GET /agent-runs/{run_id}/events`，`Content-Type: text/event-stream`；支持 `Last-Event-ID` 恢复已持久化事件，或重新 GET run 状态；事件至少包含 `id`、`event`、`data`。事件类型：`run.started`、`message.delta`、`node.started`、`node.completed`、`tool.started`、`tool.completed`、`run.waiting_approval`、`run.completed`、`run.failed`、`heartbeat`。`data` 通用字段 `run_id`、`seq`、`timestamp`，按事件扩展 `node`、`text_delta`、`tool_name`、`status`、`error_code`、`request_id`。前端按 seq 去重排序；断线重连只订阅，不重新发起写请求。敏感参数不进入事件。

### 知识库入库进度（0.8.0 扩展）

`GET /knowledge/collections/{collection_id}/events?document_id={uuid}` 使用 Bearer 认证及知识库 READ 权限；
`document_id` 可省略，省略时返回最近 100 份未删除文档的进度。响应为 `text/event-stream`，
`Cache-Control: no-cache, no-transform` 和 `X-Accel-Buffering: no`。事件格式：

```text
id: <snapshot hash>
event: progress
data: {"collection_id":"uuid","documents":[{"id":"uuid","status":"INDEXING","index_stage":"EMBEDDING","index_progress":40,"index_stats":{"completed_chunks":64,"total_chunks":273,"started_at":"ISO-8601"},"index_version":1,"updated_at":"ISO-8601", "error_code":null,"embedding_profile":"profile","requires_reindex":false}]}

```

此流发送已提交的最新状态快照：首次立即发送，后续仅变化时发送，10 秒无变化发送注释心跳。
任务全部终止后关闭，单次连接最多约 55 秒；重连重新校验 JWT 并发送最新快照，不回放历史，
`id` 仅为快照修订号，不使用 `Last-Event-ID` 补事件。每次读状态重新校验账户和 ACL；
中途失权发送 `access_denied` 后关闭，连接前失权返回 401/403/404。断连不会重提或取消索引任务。
实现与验收见 [知识库入库指南](KNOWLEDGE_INGESTION.md#sse-实时进度2026-11-20)。

## 5. HTTP 状态与错误码
400 `VALIDATION_ERROR`；401 `UNAUTHORIZED`；403 `FORBIDDEN`；404 `NOT_FOUND`；409 `STATE_CONFLICT`/`IDEMPOTENCY_CONFLICT`；413 `FILE_TOO_LARGE`；415 `UNSUPPORTED_MEDIA_TYPE`；422 `BUSINESS_RULE_VIOLATION`；429 `RATE_LIMITED`；503 `MODEL_UNAVAILABLE`/`TOOL_UNAVAILABLE`。所有错误带 request_id；对外不返回堆栈和密钥。

## 6. API 实现约定
接口表是 V1.1 开发基线；OpenAPI 由 FastAPI 生成并与前端 TS DTO 保持一致；任何改动同步更新本文件、自动化契约测试与对应阶段任务。技术页面禁止任意执行 MCP 写工具。

### 2026-11-21 联网分析与真实报价补充

分析创建支持 `market_query`、`market_urls`（最多3个公开商品URL）、`supplier_names`（最多3个全称）。
`POST /suppliers` 可用 `demo_data:false` 创建真实供应商；真实报价只接受真实供应商。
报价来源增加 `WEB_PUBLIC`、`MANUAL_CONFIRMED`，必须有配置、条件与 `confirmed:true`。
网页来源必须有 URL 并通过服务端原页面人民币明确单价校验；人工来源必须有凭证编号/来源说明。
响应保留 `evidence`、`valid_until`，审批候选返回实际来源类型。联网模式不使用 DEMO 兜底。
字段、错误、超时及有效期详见 [联网调查与真实报价](ONLINE_RESEARCH.md)。

### 采购模型流与当前阶段（2026-11-21）

分析 GET/POST 响应及认证 SSE 的快照增加 `live_progress`：
`{agent, phase, preview, received_chars, updated_at?}`。phase 包括 READING_EVIDENCE、
SEARCHING_SUPPLIER、FETCHING_MARKET、GENERATING、VALIDATING、COMPLETED。
preview 是限长、尚待最终校验的结论摘要片段；只有 READY 报告可以提交。
刷新与重连读取同一持久化作业；权限继续沿用报告和知识库 READ ACL。
详见 [实时阶段与模型流](ANALYSIS_STREAMING.md)。

### 个人知识库、分类和公开审批（2026-11-21）

`GET /knowledge/documents/{id}/file` 经身份与READ权限验证后返回原文件，支持Range/206；
PDF为application/pdf，TXT/MD为text/plain，响应no-store及nosniff。删除/不存在404，
存储文件丢失404 `SOURCE_FILE_UNAVAILABLE`。前端通过Bearer获取Blob，不把token写入文件链接。
引用链接携带片段ID和页码；PDF按片段页码定位，文本映射回原始段落，失效引用提示重新检索。
详见 [原始文件定位](KNOWLEDGE_CATALOG.md#引用跳转到原始文件2026-11-21)。

`GET /knowledge/documents/{id}/guide` 提供只读内容导览：索引正文摘录、识别标题或正文主题、
页码与片段ID，`source:INDEXED_TEXT`。目录超120条时采样并标记，未识别标题时返回最多8段摘录。
每次验证 READ 权限，仅READY可用；未就绪409 `DOCUMENT_NOT_READY`，删除/不存在404。
不调用模型或修改索引；详见 [文档导览](KNOWLEDGE_CATALOG.md#文档内容导览与检索方向2026-11-21)。

新增 `GET/POST /knowledge/categories`、`PATCH /knowledge/collections/{id}`、
`POST /knowledge/collections/{id}/publication`、`POST /knowledge/collections/{id}/withdraw`、
`GET /knowledge/publications` 与 `POST /knowledge/publications/{id}/decision`。
普通员工可创建自己的 PRIVATE 库；PUBLIC 只能由管理员通过冻结资料指纹的公开审批产生，禁止自审。
公开及待审资料只读，撤回后可编辑，已作出的审批决定保留。
集合响应增加分类路径、创建者、公开状态、有效权限；文档详情增加有效权限及只读状态。
会话创建/PATCH 支持 `knowledge_category_id`、`knowledge_collection_ids`，空列表明确不检索，
服务端验证分类后代、所选库 READ 权限和最多50库上限。消息保存检索范围与引用，确认采购时冻结该范围。
接口字段、错误和历史数据兼容详见 [知识库目录说明](KNOWLEDGE_CATALOG.md#后端接口)。

## 供应商资料流转（2026-11-24）

新增文档级持久提取、待核对档案及指定采购员READ授权接口，详见 [完整接口和事务语义](SUPPLIER_DOSSIERS.md#api)。
确认接口要求采购员/管理员角色、来源READ、当前源版本及version、人工核对勾选和说明；LINK关联已有供应商，CREATE新建，quote可选。
quote须人工确认CNY单价、整数available_qty、型号条件和时间；真实来源还须未来且30天内有效期。来源标注TEST/虚构时不能登记为真实供应商或真实报价。
同档案同请求返回原结果，不同内容或来源变化返回冲突；没有单独的LLM确认工具或自动审批入口。

## 2026-11-25 统一权限管理

`/api/v1/access` 统一按当前数据库关系计算授权。每次请求检查用户启用/未删除及凭据版本，再检查实际操作权限；系统管理权限还受 `account_type` 限制。菜单不赋予API权限，旧固定业务角色仅兼容既有对象范围与审计。

| 方法与路径 | 行为与边界 |
| --- | --- |
| GET `/access/me` | 当前本人用户信息、有效权限、全部来源、可见菜单及固定页面要求；所有登录用户可用 |
| GET `/access/permissions` | 实现中的权限目录，包含模块、系统管理分类、依赖；`permission:list` |
| GET `/access/departments` | 创建/编辑账号可选部门；`user:create` 或 `user:update` |
| GET `/access/users` | `page`/`page_size`(10/最多100)、`q`、`active`、`account_type`；管理员仅普通员工，超管可查看管理身份 |
| POST `/access/users` | 只允许用户名、昵称、部门、密码及确认、身份及目标确认；拒绝附带角色/组。新建管理员需专项权限及操作人密码 |
| GET `/access/users/{id}` | 可管理对象的个人授权、组及组内角色只读来源（group_id/group_name）、权限解释 |
| PATCH / DELETE `/access/users/{id}` | 编辑昵称/部门/启停，或软删除；本人和受保护超管不能在管理页变更；停用/删除废弃旧凭据 |
| PUT `/access/users/{id}/grants` | 按本人来源及当前委派范围替换个人额外权限；不提交role_ids以保留组继承，角色在组中配置 |
| GET / PUT `/access/delegations/{id}` | 仅超管，分别维护可授角色、可授业务权限、可管理组及创建管理员专项开关；保存需密码、原因、确认、版本 |
| PUT `/access/users/{id}/account-type` | 超管提升/降级 employee/admin；不可修改任何super_admin；清理规则见权限指南 |
| GET / POST `/access/roles` | 角色目录；创建仅超管；权限依赖闭包、编码不可变、受保护基础角色 |
| PATCH / DELETE `/access/roles/{id}` | 超管修改角色或删除未关联的非内置角色；角色内容变更立即影响所有来源 |
| GET / POST `/access/groups` | 列表按可管理范围过滤，创建仅超管；成员、组角色独立关系 |
| PATCH / DELETE `/access/groups/{id}` | 超管改角色/状态或软删除；停用组无继承权限 |
| POST `/access/groups/{id}/members` | ADD/REMOVE；校验组版本、用户版本、目标身份、当前委派范围及添加人来源；重复加入不覆盖原添加者 |
| GET / POST `/access/menus` | 菜单及固定组件白名单；按menu:list/create/update/delete实际权限操作 |
| PATCH / DELETE `/access/menus/{id}` | 多权限AND；防父子循环、路径重复、非白名单组件和危险外链；有子节点不能删除，保留入口受保护 |

编辑/删除携带 `expected_version`、`reason`、`confirmed=true`；成员编辑另含 `expected_user_version`。旧版本409 `VERSION_CONFLICT`。写操作支持UUID `Idempotency-Key`；同键同内容返回原结果，异内容409 `IDEMPOTENCY_CONFLICT`。保存与审计同事务，密码只参与HMAC摘要，不写入返回及审计。所有新建/编辑请求拒绝未知字段。

兼容 `/admin/users` 列表按新对象范围过滤，创建仅能建默认员工，不能附带角色创建超管。旧分类指定人员接口也检查当前委派范围及授权人来源；公开分类维护实际权限来自 `knowledge:category:manage`。原有密码找回限制管理对象，超管账号不走网页人工找回。

使用边界及参考V1.8的未覆盖项目见 [权限管理指南](ACCESS_MANAGEMENT.md)。


### 2026-11-25 管理员授权候选与403纠正

新增 GET `/access/users/{id}/grant-options`，要求用户角色及单独授权操作权限、目标范围校验，只返回当前操作者可分配给该目标的角色ID、权限ID及can_edit/reason。普通员工不获得系统管理候选；角色的全部权限必须在管理员当前委派范围内，角色内容变化后候选随即重算。空范围返回200和明确说明；既有越权写入继续403，不自动为admin扩权。

前端授权窗口仅显示范围内候选，空范围禁用保存并提示超管配置。操作403刷新权限，只有当前页面实际权限丢失才导航403；授权范围拒绝保留表单及后端具体原因。

## 2026-11-25 用户组直接权限与菜单委派

以用户最新规则覆盖此前参考V1.8的组角色必经与菜单超管专属限制：

- POST `/access/groups` 新增 `permission_ids`（默认空），允许不选择任何角色直接授予组权限。
- PATCH `/access/groups/{id}` 新增可选 `permission_ids`；省略保留既有直接权限，传空数组清空。与组版本、修改原因、确认、审计及幂等在同一事务保存，必须满足权限依赖。GET组列表返回直接权限IDs。
- 成员加入同时检查组的直接权限和兼容角色权限；直接组权限不能绕过目标身份、当前委派或添加人来源检查。
- GET `/access/me` 来源新增 `GROUP_PERMISSION`，包括组名、组ID和授权人；多组直接权限、个人额外权限及历史角色来源并集生效。停用、退组及修改组权限下次请求立即重算。
- `menu:list/create/update/delete` 改为可授予管理员或普通员工的功能权限，后三者依赖 `menu:list`。菜单写接口取消超管身份硬限制，只校验对应有效权限及原有版本/审计/输入保护。
- GET `/access/menus` 增加 `permission_options`，授权菜单维护人员无需用户列表或全局权限目录权限即可配置菜单绑定。已有组件白名单、最低页面权限、父子关系及保留入口限制继续生效；配置菜单不改变任何用户授权。
- 新建普通员工默认不加入组、不预置业务页面权限。旧账号原默认员工角色的基础功能通过兼容组保持，新账号按组和额外权限显示业务页面。
- 采购助手执行采购操作与工具调用也按最新有效权限检查，分析任务重新检查发起人有效性；隐藏页面不能通过模型工具绕过权限。

角色关系仅兼容保留，不是新组授权的必经步骤。使用及边界以 [最新权限指南](ACCESS_MANAGEMENT.md) 为准。

权限目录另返回 assignable_to_group / assignable_to_role，配置窗口据此排除受保护身份专属及专项直接授权项，避免展示无法保存的组/角色权限选项。

### 2026-11-25 组内角色与统一逻辑删除

- 迁移0020把旧直接角色转为组成员/组内角色，GET用户详情的roles只读且source=GROUP。PUT用户grants只需permission_ids；旧客户端非空role_ids转换为组关联，空列表不移除继承组。
- 迁移0019为46张应用表统一增加is_delete布尔字段。DELETE端点及撤销关系只更新标记，列表、计数、查找、鉴权和检索默认排除删除记录；无公开include_deleted开关。
- 用户/角色/组/菜单删除回执含is_delete=true；原204响应保持不变。文档删除响应保留DELETED状态并返回is_delete=true，原文件与片段保留但不可检索/下载。
- 分类和菜单路径删除后可重建，成员和授权可再次添加。账号名、角色和组编码不复用；需要版本、原因、二次确认的接口要求继续执行。已公开知识库的撤回/删除审批规则不变。

### 管理员委派角色覆盖校验（2026-11-25）

PUT `/access/delegations/{id}` 中，role_ids表示允许向普通员工转授的组内角色，permission_ids必须覆盖这些角色的全部权限。缺项返回400 VALIDATION_ERROR，message给出缺少的权限名称和编码；details.missing_permissions为{id,code,name}列表，details.roles为{code,name,missing_permission_codes}列表。失败不保存范围或增加用户版本。补齐范围不会给目标管理员本人授予业务功能，后端仍校验超管身份、密码、版本、业务权限分类、幂等和审计。

页面增加三份配置的说明、实时缺项清单及显式“补齐所选角色权限”按钮；也可取消不需要的角色，仅转授单项权限。操作示例见[管理员委派指南](ACCESS_MANAGEMENT.md#管理员委派怎么配置以及这条报错是什么意思)。

### 指定审批链与采购抄送（2026-11-25）

迁移0021新增users.manager_id（禁止指向自身）、approval_rules.department_id/assignee_id及procurement_copies。审批优先使用申请人部门的有效专属规则，无专属规则才使用全公司金额规则；专属规则金额或级别不完整返回422，不回落到其他部门。一级已有直属领导时严格指定该人，停用、删除、无approval:use或自审/重复时拒绝提交；其他明确指定审批人同样实时校验。未配置直属关系的旧账号保留原选择方式。

审批规则创建/更新支持department_id、assignee_id；响应增加department_name、assignee_username，同级有效金额区间只在同部门或同全局范围内检查重叠。任务在提交时冻结具体审批人。

新增GET `/procurement-copies?page=1&page_size=10&unread_only=false`，分页仅返回当前收件人的记录；新增POST `/procurement-copies/{id}/read`，核验当前收件人及报告源READ，首次阅读记录时间及审计，重复阅读不重复写审计。接口要求procurement:copy:view（依赖procurement:use），无关人员不得读取或标记他人记录；抄送不自动授予私有知识原文READ。

最后一级批准时，与审批决定同事务为当前采购部有接收权限的启用人员生成站内抄送，唯一索引防止幂等重放重复投递。领导通过、财务待审或驳回时不发送。此通知不调用外部邮件/短信，也不代替采购履约操作。采购详情增加copy_count，现有PROCUREMENT角色新增接收权限；仅抄送查看权限也不授予履约权限。
