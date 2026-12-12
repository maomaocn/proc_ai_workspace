# 数据库设计 V1.1（PostgreSQL 16）

## 知识库目录增量（2026-11-21，迁移0012）

新增 `knowledge_categories` 多级分类和 `knowledge_publications` 公开申请/审核快照，
知识库增加分类、说明和公开状态，唯一名称改为同创建者内唯一。PUBLIC 必须为 APPROVED，
同库只能有一个待审申请；审核快照指纹校验和行锁阻止未审核资料被公开。
审批决定保留，公开撤回以独立时间字段记录。
`chat_sessions` 保存分类和知识库ID列表，消息保存当时范围与引用，`purchase_requests`
保存确认时的ID列表；历史手工采购为NULL，新会话空列表明确禁用RAG默认库。
既有知识库归入通用资料，原文档、片段、向量、ACL及采购记录保留。
操作与迁移语义见 [知识库目录](KNOWLEDGE_CATALOG.md)。

## 1. 统一约束
所有主键 UUID；时间 `timestamptz` 存 UTC；金额 `numeric(14,2)`，币种 MVP 仅 CNY；数量整数；业务状态用 CHECK 或受控 enum；`created_at`、`updated_at` 默认审计。外键与索引必须经 Alembic 迁移。数据库连接使用独立最小权限账户；禁止生产自动建表。

## 2. 核心实体与约束
| 表 | 必需字段（除 id、时间） | 关键约束/索引 |
|---|---|---|
| departments | name | name UNIQUE |
| users | username, password_hash, department_id, is_active | username UNIQUE；password_hash 非明文 |
| user_roles | user_id, role | (user_id, role) UNIQUE；role 属于 EMPLOYEE/APPROVER/PROCUREMENT/ADMIN/TECH_ADMIN |
| chat_sessions | owner_id, title, archived_at | (owner_id, updated_at) 索引 |
| chat_messages | session_id, sender, content, status, run_id | (session_id, created_at) 索引；content 限长 |
| knowledge_collections | name, visibility, created_by | collection 名称非空；按库 ACL 授权 |
| knowledge_acl | collection_id, principal_type, principal_id, permission | 唯一授权键 |
| knowledge_documents | collection_id, filename, sha256, mime_type, size_bytes, storage_path, status, uploaded_by, index_version, error_code | 同库活跃 sha256 唯一；size_bytes>0；状态 PENDING/INDEXING/READY/FAILED/DELETED |
| knowledge_chunks | document_id, chunk_index, content, page_number, vector_id | (document_id,chunk_index) UNIQUE；向量删除同步 |
| inventory_items | sku, category, model, available_qty, reference_price, active | sku UNIQUE；available_qty>=0 |
| suppliers | name, active, demo_data | name 非空 |
| supplier_quotes | supplier_id, inventory_item_id, unit_price, currency, quoted_at, source_type | unit_price>0；来源明确 DEMO |
| purchase_requests | requester_id, title, category, item_description, quantity, unit_price_limit, total_budget, purpose, priority, notes, status, version, linked_run_id | quantity>0；金额>0；version>=0；(requester_id,created_at) 索引 |
| purchase_candidates | request_id, item_id, supplier_id, quantity, unit_price, total_price, source_quote_id | total_price 服务端 Decimal 计算 |
| approval_rules | min_amount, max_amount, stage, approver_role, active | min>=0；max>min 或 NULL；禁止有效规则冲突/缺口 |
| approval_tasks | request_id, stage, assignee_id, status, decision_comment, decided_at | (request_id,stage,assignee_id) UNIQUE；待办索引 |
| approval_decisions | task_id, actor_id, action, comment, idempotency_key, created_at | (actor_id,idempotency_key) UNIQUE；不可变更 |
| agent_runs | user_id, request_id?, graph_thread_id?, run_type, status, started_at, finished_at, error_code, model_provider, max_steps, total_timeout_ms, step_count, tool_call_count, retry_count | graph_thread_id UNIQUE（非空时）；run_type 为 WORKFLOW/HARNESS/CHAT；状态索引；限额大于 0 |
| agent_steps | run_id, step_index, node_name, tool_name, status, duration_ms, input_summary, output_summary, error_code, started_at, finished_at | (run_id,step_index) UNIQUE；敏感字段脱敏 |
| agent_events | run_id, seq, event_type, data_json, created_at | (run_id,seq) UNIQUE；只存脱敏事件 |
| mcp_servers | name, transport, config_ref, enabled, health_status | 不存明文凭据 |
| tool_policies | tool_name, allowed_roles, read_only, enabled, max_calls_per_run | 拒绝优先；最小权限 |
| audit_events | actor_id, action, resource_type, resource_id, before_json, after_json, request_id, created_at | 只追加，不允许业务接口修改 |

## 3. 业务关系
部门 1:N 用户；用户 N:M 角色；用户 1:N 会话、采购单；会话 1:N 消息；知识库 1:N 文档 1:N 分块；采购单 1:N 候选方案与审批任务；运行 1:N 步骤；采购单与 run 可关联但不强制一一对应。

## 4. 状态机与事务
采购：`DRAFT→SUBMITTED→PENDING_APPROVAL→APPROVED→ORDERED→RECEIVED→CLOSED`；`PENDING_APPROVAL→REJECTED`；`DRAFT→CANCELLED`。SUBMITTED 为短暂内部状态，提交 API 返回 PENDING_APPROVAL 或明确错误。审批任务：PENDING→APPROVED/REJECTED，禁止反向变更。
- 申请提交、审批决策、状态变更均在数据库事务中完成；使用版本号 compare-and-swap 或 `SELECT ... FOR UPDATE`；记录审计事件。
- 多级审批按 stage 升序创建/激活任务；任何阶段拒绝则整单 REJECTED；全部批准才 APPROVED。
- 审批幂等键必须持久化并对 actor 作用域唯一；同键同请求返回原结果，同键不同请求返回 409。
- MCP 和 LLM 不能直接更新审批任务或采购状态。
- M6 履约复用 `purchase_requests.version`、`idempotency_records` 和 `audit_events`，不新增重复
  状态表；只有 `PROCUREMENT` 可按相邻状态推进，状态、版本、幂等响应和审计在同一事务提交。

## 5. 删除与保留
知识库删除使用 DELETED 状态，后台同步移除向量并清理文件；删除失败进入可重试队列，检索立即过滤 DELETED；业务审计不级联删除。演示数据可通过专用 seed 命令创建，不得在生产自动重置。

## 6. 供应商资料核对增量迁移0016（2026-11-24）

- `suppliers.credit_code` 可空，非空时唯一；`profile`保存人工核对后的联系方式等业务档案，原背景核验字段独立保留。
- `supplier_extractions` 以document_id/index_version唯一，固定原SHA；PENDING/RUNNING/READY/FAILED/STALE持久状态，保存实际使用的提取方式及警告。
- `supplier_dossier_drafts` 保存不可覆盖的proposed/evidence及人工reviewed_profile、supplier_id、quote_id、操作者、时间和说明，version支持并发控制、confirmation_hash支持同内容重试。
- 确认的供应商、选填报价、核对状态和审计同事务提交；重复名称/信用代码/报价冲突全部回滚。原资料、关联档案及审计不级联物理删除。
- 报价evidence可记录人工核对available_qty，工具、报告与审批使用它和目录数量的较小值；没有该字段的既有报价沿用目录数量。
- 全局报价只保存核对记录及源文档版本ID和人工确认的交易字段，不复制私有原文；源档案读取仍校验知识库权限。

## 2026-11-25 管理身份与关系授权

迁移0017复用原有用户及部门，新增12张关系表，采用PostgreSQL与UUID，保持既有业务外键和审计有效。

| 表 | 字段及约束 |
| --- | --- |
| users（扩展） | account_type(employee/admin/super_admin) CHECK、nickname、deleted_at、version；auth_version用于停用、删除和身份变更后废弃旧凭据 |
| roles | id、code唯一不可变、name、description、active、is_builtin、version；既有业务角色迁移为内置记录 |
| permissions | id、code唯一、name、module、is_system_management、dependencies JSONB；仅登记真实实现 |
| user_roles（扩展） | role编码外键到roles.code；新增grantor_id及source；用户/角色/授权人来源唯一，系统来源以NULL授权人唯一化 |
| role_permissions | role_id/permission_id联合主键，权限反向索引 |
| user_permissions | user_id/permission_id/grantor_id唯一；保留独立授权来源，用户和授权人外键RESTRICT |
| user_groups | code唯一不复用；有效name部分唯一索引；description、active、deleted_at、created_by、version |
| user_group_members | group_id/user_id唯一；added_by保留真实添加人；反向索引，不复制组角色到直接关系 |
| group_roles | group_id/role_id联合主键，grantor_id；角色反向索引 |
| admin_grantable_roles | admin_id/role_id联合主键；与管理员本人的可用角色独立 |
| admin_grantable_permissions | admin_id/permission_id联合主键；仅可转授业务权限 |
| admin_manageable_groups | admin_id/group_id联合主键；组、角色和权限范围分别校验 |
| menus | parent_id自关联；kind、name、path唯一、component_key、external_url、icon、sort、active、hidden、version |
| menu_permissions | menu_id/permission_id联合主键，多权限AND；导航按实际有效权限生成 |

授权管理复用audit_events和idempotency_records，在同一事务中写入审计及幂等回执。角色编码关联保留历史ROLE ACL兼容；不以用户名、角色名称或组名称判断身份。迁移将历史公共分类委派转换为个人权限关系，旧布尔字段仅保留兼容展示。重复运行演示初始化不会自动补回既有账号被撤销的角色。

每次请求从当前数据库重算有效权限，无Redis或权限缓存；组停用、角色停用、成员移除及角色权限变化均无需等待过期。写事务通过互斥锁串行最终授权与版本重检，避免并发覆盖、撤权后越权写入或破坏超管保护。原审批分配、申请人不可自审、KB所有权与ACL仍独立执行。参考需求中入组审批及邮件/运维表未创建空壳，范围见权限指南。

## 2026-11-25 组直接权限与菜单可委派修订

迁移 `20261125_0018` 新增 `group_permissions(group_id, permission_id, grantor_id, created_at)`，组/权限联合主键，权限反向索引，外键RESTRICT保留来源。用户通过user_group_members继承直接组权限，使用user_permissions表达额外授权；group_roles/user_roles及role_permissions兼容原业务记录，无需为新组增加角色。

菜单权限在目录中标记为可委派功能权限，写动作依赖menu:list。其他身份保护、用户授权及超管范围限制保留；菜单的维护资格不使账号成为管理员。菜单和页面继续关联真实权限，最终有效权限取当前所有启用来源并集及依赖筛选结果。

迁移把默认员工角色已有的基础权限显式转入“既有员工基础权限”组并保留既有成员，新账号不自动加入。默认员工角色成为零权限兼容标识；旧采购员、审批人等角色及其原有授权继续保留。迁移不删除采购、审批、知识库、账号或审计；修改组省略permission_ids保持兼容，显式传空才清除直接权限。

## 2026-11-25 全表逻辑删除与角色组迁移（0019、0020）

所有46张SQLAlchemy应用表新增is_delete BOOLEAN NOT NULL DEFAULT false，由Base统一继承。历史deleted_at非空及文档DELETED回填true，已删资料库的文档/切片及会话消息同步标记。ORM默认注入未删除过滤；实例删除及ORM DELETE转换成UPDATE，底层编译DELETE防误用。历史只读元数据入口不参与鉴权。

可复用自然键采用WHERE is_delete=false唯一索引：成员、个人授权来源、知识库ACL、同级分类、文档切片索引/向量ID、采购候选、资料库名称、文档摘要、待审批申请与菜单路径。username、role.code、group.code保持保留。联合主键关系显式重新授权时复用历史行，操作审计同事务保留；UUID关系保留旧行并建立新行。

user_groups增加nullable legacy_role_code/legacy_grantor_id/legacy_source，旧user_roles按独立来源建立组、组角色与成员，原行标为is_delete=true后不参与授权。新增用户不写user_roles；有效权限只来自组直接权限、组内角色权限、个人额外权限及受保护超级管理员身份，依赖和身份限制继续校验。删除知识文档保留原文件及切片行，仅清理派生向量索引；不提供自动物理清理或数据丢弃降级迁移。

## 2026-11-25 直属关系、部门审批与站内抄送（0021）

users新增nullable manager_id自引用外键及反向索引，check禁止manager_id=id。approval_rules新增nullable department_id与assignee_id外键/索引，原行保持NULL；全局规则与部门专属规则分开检查有效金额重叠。未配置新字段的旧数据保持原行为，演示部门可配置全部金额的两级专属规则。

新增第47张应用表procurement_copies：UUID id、request_id、recipient_id、read_at、created_at、updated_at、is_delete BOOLEAN NOT NULL DEFAULT false。request/recipient外键RESTRICT，(request_id,recipient_id)仅未删除记录唯一，(recipient_id,created_at)索引。记录与最终审批决定、审计同事务保存；未读/已读来自read_at，逻辑删除与全局过滤一致。权限目录和菜单新增procurement:copy:view及抄送我的，PROCUREMENT权限组合增加接收能力，后端仍检查收件人及来源权限。

完整虚构账号、直属关系、组权限、个人知识库READ、库存、档案来源、报价和多阶段采购记录仅填充到独立procurement_flow_test数据库。初始化器校验环境和精确库名，保留已有数据及人工修改，见PROCUREMENT_DEMO.md。


## 当前单一工作区（2026-11-25，覆盖早前双环境说明）

当前仅使用enterprise_ai_agent_hub业务库、5173页面和8000 API。同一项目原独立测试数据已增量合并，包括身份、组权限、原文、向量、采购、审批和LangGraph检查点。原库记录不覆盖，同名而公开状态不同的资料库保留独立导入副本；迁入账号请在当前入口重新登录，旧测试记住登录记录已撤销。

正常启动为`docker compose up -d`。compose.procurement-test.yaml只引用同一compose.yaml和同一项目/卷；不再运行5174、5175、18005，也不再启动额外测试数据库。旧数据卷和停机备份仅供恢复，未挂载给运行服务。当前本地Ollama保留，演示报价通过WEB_RESEARCH_ENABLED=false使用登记数据；需要重新准备夹具时显式开启PROCUREMENT_DEMO_ENABLED，仅local及精确主库名可执行。

原测试资料中的TEST字样仅表示虚构演示来源，不表示当前仍存在第二套服务。具体账号、流程和资料见[当前演示手册](PROCUREMENT_DEMO.md)。
