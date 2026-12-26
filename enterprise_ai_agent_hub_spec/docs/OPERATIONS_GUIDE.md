# M6 本地操作手册

> 0.8.0（2026-11-20）更新：运行模型改为本地 Ollama，知识库新增批量后台入库及五种切分。
> 当前配置、API、迁移及性能实测以 [知识库入库指南](KNOWLEDGE_INGESTION.md) 为准；下文保留原阶段设计与操作记录。


## 1. 适用范围

本手册面向本地教学和验收环境。库存、下单、收货和关闭仍为本地模拟；报价支持标识明确的真实网页/人工凭证来源及历史 DEMO 数据，
不代表生产 ERP、真实供应商、支付或物流操作。

## 2. 启动与检查

```bash
cp .env.example .env             # 已有 .env 时不要覆盖
POSTGRES_PORT=55432 APP_VERSION=0.7.0 docker compose up --build -d
docker compose ps
curl --fail http://localhost:8000/healthz
curl --fail http://localhost:8000/readyz
curl --fail http://localhost:5173/api/readyz
```

前端、API 和 OpenAPI 分别位于 `http://localhost:5173`、`http://localhost:8000` 和
`http://localhost:8000/docs`。默认 Mock LLM/Embedding 无需 API Key。

## 3. 迁移与 Seed

API 启动脚本先执行 `alembic upgrade head`，再在非生产环境执行幂等 seed。当前项目迁移应为
`20261022_0007 (head)`；M6 复用已有状态、幂等和审计结构，并通过增量迁移将普通聊天
运行与 Harness 运行明确区分。迁移只替换 `agent_runs.run_type` 检查约束，不删除业务数据。

```bash
docker compose exec -T api alembic current
docker compose exec -T api alembic check
docker compose exec -T api python -m app.db.seed
```

Seed 只补充缺失的演示账号和数据，不清空现有记录。生产环境必须设置
`SEED_DEMO_DATA=false` 并替换 `JWT_SECRET_KEY`。

## 4. 质量与交付验收

```bash
docker compose exec -T api ruff check .
docker compose exec -T api pytest -q
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
npm --prefix frontend audit
conda run -n proc_ai_workspace python scripts/m6_smoke.py --requests 40
```

冒烟脚本只执行健康、OpenAPI、401 和授权 GET 请求，不创建或修改采购数据。

## 5. 日常运维

```bash
docker compose logs --tail=200 api
docker compose logs --tail=200 frontend
docker compose logs --tail=200 db
docker compose restart api frontend
docker compose down              # 保留数据卷
```

API 应用日志使用单行 JSON，包含 `request_id`、路由模板、状态码、耗时及鉴权后的用户 UUID/
角色。日志不记录请求体、查询参数、Authorization、Cookie、对话内容、文档正文或 API Key。
容器已关闭会记录原始 URL 的 Uvicorn access log；响应头 `X-Request-ID` 可用于关联 JSON
日志和数据库 `audit_events`。

不要执行 `docker compose down -v`，除非明确决定删除本地数据库、上传文件和 Chroma 数据。
升级前可使用 PostgreSQL 工具备份：

```bash
docker compose exec -T db pg_dump -U app -d enterprise_ai_agent_hub -Fc > local-backup.dump
```

本项目不承诺生产级高可用。应用回退前必须先确认旧版本能够读取当前 schema；禁止以删除表、
清空数据卷或强制降级迁移作为常规回退手段。

## 6. 安全边界

- `.env`、真实 API Key、生产账号和数据库备份不得提交 Git。
- `TECH_ADMIN` 只能观察技术运行并试用白名单只读 MCP 工具。
- `ADMIN` 不能审批或推进采购履约；履约写入仅允许 `PROCUREMENT`。
- 写接口不自动重试；客户端复用原 `Idempotency-Key` 查询同一操作结果。
- MCP、LLM、RAG 和用户输入均视为不可信数据，不能改变后端权限或状态机。

账号、角色矩阵和各角色操作流程见 `USER_GUIDE.md`。


## 联网取证配置与故障定位（2026-11-21）

默认启用 `WEB_RESEARCH_ENABLED=true`、`WEB_SEARCH_PROVIDER=bing_rss`，无需 Key。
网站限流、robots 禁止或无明确商品价格会在报告中保留失败/待核验，不启用 DEMO 兜底。
无法验证的网页报价返回 `QUOTE_SOURCE_UNVERIFIED`；有真实凭证时由采购员选择人工确认来源。
模型始终走本地 Ollama，公网只用于公开搜索和页面抓取。更多设置见 [联网指南](ONLINE_RESEARCH.md)。
迁移 `20261121_0010` 为增量迁移；不要重置业务卷或向量卷。存在真实报价时禁止降级回只支持示例来源的旧约束。


## 当前单一工作区（2026-11-25，覆盖早前双环境说明）

当前仅使用enterprise_ai_agent_hub业务库、5173页面和8000 API。同一项目原独立测试数据已增量合并，包括身份、组权限、原文、向量、采购、审批和LangGraph检查点。原库记录不覆盖，同名而公开状态不同的资料库保留独立导入副本；迁入账号请在当前入口重新登录，旧测试记住登录记录已撤销。

正常启动为`docker compose up -d`。compose.procurement-test.yaml只引用同一compose.yaml和同一项目/卷；不再运行5174、5175、18005，也不再启动额外测试数据库。旧数据卷和停机备份仅供恢复，未挂载给运行服务。当前本地Ollama保留，演示报价通过WEB_RESEARCH_ENABLED=false使用登记数据；需要重新准备夹具时显式开启PROCUREMENT_DEMO_ENABLED，仅local及精确主库名可执行。

原测试资料中的TEST字样仅表示虚构演示来源，不表示当前仍存在第二套服务。具体账号、流程和资料见[当前演示手册](PROCUREMENT_DEMO.md)。
