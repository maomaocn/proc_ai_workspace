# 知识库解析与并发入库 — 0.8.0

本次扩展依据 2026-11-20 用户要求，参考 `class1021/教学大纲/day15/integrated_qa`
中 `m01_documents` 的五种切分及大 PDF 页段并行设计，接入现有 PostgreSQL、Chroma、ACL 和 Vue 工作台。
历史 M0～M6 报告保留当时的 Mock 默认配置；本版本运行时默认使用本地 Ollama。

## 本地模型与启动

```bash
ollama pull qwen2.5:7b
ollama pull bge-m3:latest
# 已经运行 Ollama 应用时，不需要再次启动 serve。
ollama serve
POSTGRES_PORT=55432 docker compose up -d --build
```

- 对话/采购意图：`OLLAMA_CHAT_MODEL=qwen2.5:7b`，原生 `/api/chat`，JSON schema 输出与服务端校验。
- 文档向量、查询向量、语义切分：`OLLAMA_EMBEDDING_MODEL=bge-m3:latest`，原生 `/api/embed`。
- 主机：`OLLAMA_BASE_URL=http://localhost:11434`。
- 容器：`COMPOSE_OLLAMA_BASE_URL=http://host.docker.internal:11434`，不使用容器自己的 localhost。
- 模型不可用或向量返回异常会明确失败，不自动改用云端模型或 Mock。
- Mock 只在确定性自动化测试中显式启用；旧 OpenAI-compatible 适配器保留为历史契约测试，运行时工厂不提供该选项。
- 文档与查询使用同一向量模型；Qwen3 查询增加检索任务前缀，Nomic 模型分别使用 query/document 前缀。
- 采用模型原生向量维度；`EMBEDDING_DIMENSIONS` 仅作用于测试 Mock。

Ollama 接口依据：[Chat](https://docs.ollama.com/api/chat)、[Embed](https://docs.ollama.com/api/embed)。
未引入在线解析、云端 OCR、云端向量或云端重排服务。

## 页面操作

1. `admin` 登录企业知识库，可直接创建知识库并选择是否允许员工读取。
2. 在上传区选择切分方式、片段长度、重叠或语义阈值，批量选择文件。
3. 提交后立即显示每份文件的接收结果；成功文件进入后台队列，非法文件或重复文件独立报错。
4. 文档列表自动更新“解析原文→切分文档→生成向量→写入索引”的状态、百分比与最终耗时。
5. 进入文档详情可查看原文片段、页码、实际配置、模型、阶段耗时、缓存统计。
6. 详情页修改配置后点击“按此配置重建索引”。只修改表单不会改变现有索引。
7. 处理失败后检查文档或 Ollama 服务，再重建索引重试；活动任务不能同时删除或重建，返回 409。

默认单文件 20 MiB、每批 20 个、单批合计 100 MiB。Nginx 上传体上限为 110 MiB，留有 multipart 开销；
如增大后端批量上限，需同步调整 `frontend/nginx.conf`。每批独立处理错误，不撤销已接收的其他文档。

## 解析与切分

支持 PDF 文字层、扫描 PDF 的本地 OCR、UTF-8 TXT/Markdown。清理不可存储的控制字符，保留段落边界。
PDF 使用物理页码且不跨页合并，TXT/Markdown 为逻辑页 1。PDF 恢复和校准的当前流程见[扫描 PDF 入库规范](CURRENT_REQUIREMENTS.md#扫描-pdf-入库)。
扫描页首轮使用 PaddleOCR 的 PP-OCRv5 Server 模型，CPU 推理将文字检测长边限制为 960 像素。失败时由 Tesseract 接续，可疑字段按原页坐标复识别。运行环境和经校验的权重随 API 镜像部署，识别在本地完成。切换引擎后可用「重建索引」重新识别既有文档的未确认扫描页。
集中核验可疑报价字段时，视觉模型从原页局部独立抄录字段，不接收前两次 OCR 的结果。文档详情的「查看识别过程」提供三个读数和原图局部。当前默认使用宿主机 Ollama 的 `qwen3-vl:2b`，可通过 `ollama pull qwen3-vl:2b` 安装；将 `KNOWLEDGE_OCR_VISION_MODEL` 设为空可停用视觉复核。
Markdown 沿用文本解析，不宣称支持完整标题树、表格结构或图片理解。

| 策略 | 行为 | 重叠 |
|---|---|---|
| recursive | 依次按段落、换行、中文标点、空格递归拆分，并合并至长度上限 | 目标重叠，受边界及最大长度约束 |
| fixed | 固定长度窗口 | 无 |
| overlap | 步长为片段长度减重叠长度的窗口 | 指定字符数 |
| paragraph | 按空行段落，超长段落再按上限切分 | 无 |
| semantic | 本地 Ollama 句向量相邻余弦相似度识别主题边界，同时限制长度 | 无 |

片段长度为 **100～4000 字符**，非 token；重叠 **0～1000 字符且小于片段长度**。
默认 recursive / 700 / 100。不使用重叠的策略会将保存的重叠值归一化为 0。
语义阈值为 0～1，默认 0.65；语义切分会产生额外句向量计算，通常慢于字符切分。
同一页的完全相同片段去重；不同文档/页仍保留独立来源。
迁移前文档标记为 `legacy`，可以保留或在重建时切换到新策略。

## 并发与缓存

| 环节 | 实现 |
|---|---|
| 上传响应 | 只完成校验、文件保存与元数据持久化，返回 202，不等待向量化 |
| 文档间并发 | PostgreSQL 文档行作为持久化队列，每 API 进程默认 2 个异步消费者，各自持有独立会话 |
| 阻塞操作 | 文件读写、PDF 解析、字符切分及 Chroma 操作移出 ASGI 事件循环，交给线程 |
| PDF 大文件 | 40 页以下串行；达到阈值按页段 spawn 多进程，按页数估计并限制为最多 4 个进程、CPU 数及物理页数 |
| PDF 资源限制 | 同一 API 进程同时只启动一组 PDF 解析进程池，避免多文件各自开满进程 |
| 向量化 | 每批默认 32 条、共享信号量最多 2 个并发请求；固定数量工作协程，保持输入顺序 |
| 写库 | Chroma 与 PostgreSQL 均分批默认 128 条，SQL 使用 bulk insert；Chroma 本地操作用线程锁串行保护，完成后统一发布 READY |
| 列表查询 | SQL 聚合片段数量，进度轮询不加载全部片段正文 |
| 原文缓存 | 原始文件旁保存带解析版本的页文本缓存，重建时无需重复提取 PDF |
| 向量缓存 | 按模型命名空间和内容哈希复用相同片段；不同页保留独立引用元数据 |

索引状态先持久化，再开始后台处理；进程重启后会重新拾取 PENDING/INDEXING 文档。
PostgreSQL 会话级 advisory lock 在跨协程、跨 API 进程间保护同一文档；崩溃时锁由数据库释放。
取消任务恢复为 PENDING；超时及正常失败标记为 FAILED，等待显式重试，避免无限重复消耗模型资源。
默认总任务限时 1800 秒；进度是按阶段及批次估算，不是剩余时间预测。

批次写入失败时清理本次部分向量，不发布 READY；检索始终重新检查 PostgreSQL 的 READY 和片段 ID，
旧或部分向量不能形成可见引用。重建成功后清理旧代向量；重建期间该文档暂不可检索。

Chroma 为本地 `PersistentClient`，按向量模型/查询格式创建独立 collection，避免不同维度或语义空间混用。
元数据、片段正文、ACL 仍以 PostgreSQL 为准。切换模型后，已有文档需要显式重建；旧数据不自动删除。列表和详情会明确标记“模型已变更，待重建”。
模型同名标签被替换为新权重时也应安排全量重建，不依赖标签名判断权重是否变化。

## 关键配置

| 环境变量 | 默认值 |
|---|---:|
| `KNOWLEDGE_SPLIT_MODE` | recursive |
| `KNOWLEDGE_CHUNK_SIZE` / `KNOWLEDGE_CHUNK_OVERLAP` | 700 / 100 |
| `KNOWLEDGE_MAX_UPLOAD_FILES` | 20 |
| `KNOWLEDGE_MAX_BATCH_BYTES` | 104857600 |
| `KNOWLEDGE_INDEX_WORKERS` | 2（1～4） |
| `KNOWLEDGE_INDEX_BATCH_SIZE` | 128 |
| `KNOWLEDGE_INDEX_TIMEOUT_SECONDS` | 1800 |
| `KNOWLEDGE_PDF_WORKERS` | 4（设 1 强制串行） |
| `KNOWLEDGE_PDF_MIN_PAGES` / `KNOWLEDGE_PDF_PAGES_PER_WORKER` | 40 / 60 |
| `KNOWLEDGE_OCR_ENGINE` | paddleocr，可切换为 tesseract |
| `KNOWLEDGE_PADDLEOCR_TIMEOUT_SECONDS` | 45 |
| `KNOWLEDGE_OCR_VISION_MODEL` | qwen3-vl:2b |
| `KNOWLEDGE_OCR_VISION_TIMEOUT_SECONDS` | 30 |
| `EMBEDDING_BATCH_SIZE` / `EMBEDDING_CONCURRENCY` | 32 / 2 |
| `MODEL_REQUEST_TIMEOUT_SECONDS` / `EMBEDDING_REQUEST_TIMEOUT_SECONDS` | 120 / 120 |

默认 40～120 页最多 2 个解析进程，121～180 页最多 3 个，181 页及以上最多 4 个。
这是启发式配置，进程启动有开销；可使用下方脚本实测。增加 API 进程数时，各自的文档/模型/PDF 限额会相加，
需按本地 Ollama 显存、CPU、数据库连接与内存调整；更多并发不保证更快。
本地 `PersistentClient` 部署使用单个 API 进程；PDF 子进程只解析文本，不接触数据库。
需要多个 API/索引进程时，应先把 Chroma 改成独立服务，不能仅凭文档锁就让多个进程直接写同一路径。

## API

- `GET /api/v1/knowledge/configuration`：已登录用户可读取实际模型名称、默认切分配置和上传上限，不返回密钥。
- `POST /api/v1/knowledge/collections`：ADMIN 创建知识库。
- `POST /api/v1/knowledge/documents/batch`：multipart 的 `collection_id`、重复 `files` 字段、`index_settings` JSON 字符串；返回 202 与 `items/accepted/rejected`。
- `GET /api/v1/knowledge/documents`：分页列表，增加配置、阶段、百分比、耗时、模型等字段。
- `GET /api/v1/knowledge/documents/{id}`：详情含原文片段及页码。
- `POST /api/v1/knowledge/documents/{id}/reindex?background=true`：可选 JSON 切分配置，返回 202。
- 单份和多份新文档都通过 `/api/v1/knowledge/documents/batch` 上传。页面按文档状态显示处理进度，脚本在 `READY` 后读取索引结果。

`index_settings` 示例：

```json
{"split_mode":"recursive","chunk_size":700,"chunk_overlap":100,"semantic_threshold":0.65}
```

数据迁移为 `20261120_0008`，新增 JSONB 配置/统计、阶段、进度和模型标识列，不重建业务表、不清空数据。
旧文档保留旧配置标识，未自动发起重建或模型请求。

## 验证与实测（2026-11-20）

下方 0.8.0 首轮入库数据使用当时的 `qwen3-embedding:0.6b`，保留作历史记录；
当前默认已按用户要求切换为 `bge-m3:latest`。同一 PDF 的 273 个片段，批次 32、并发 2，
预热后各两轮向量化均值：Qwen3 14.2208 秒，BGE-M3 11.6158 秒，耗时减少约 18%。
该比较未复用知识库向量缓存，仅对比速度，未评价检索质量。


在隔离 PostgreSQL 中执行全量测试：**后端 75 项通过**，覆盖原有采购审批链路及新增切分、
PDF 串并行一致性、控制字符清理、本地模型请求协议、批量部分错误、权限/体积限制、后台恢复、
并发文档锁、向量部分失败清理、超时、取消恢复及缓存复用。
前端 **14 项通过**，包含新增批量文件与配置提交、错误呈现、数量限制、轮询与卸载停止。
Ruff、ESLint、TypeScript、前端构建及 Alembic schema 漂移检查通过。

使用参考项目的 140 页《AI大模型企业面试宝典.pdf》和一份短 Markdown，实际调用本机 Ollama：

| 项目 | 实测 |
|---|---:|
| 两份文件批量上传响应 | 0.039 秒（返回后台排队状态） |
| PDF 首次解析/切分/生成向量/写库 | 16.2794 秒，273 个片段 |
| 其中 PDF 提取原文 | 2.0716 秒，实际 3 个子进程 |
| 其中向量化 | 13.9009 秒 |
| 其中写库 | 0.2958 秒 |
| 同配置 PDF 重建 | 0.6238 秒，复用 273 条向量、0 条重新计算 |
| 两文件首轮端到端（含排队及轮询） | 17.6376 秒 |
| 两文件缓存重建端到端 | 1.8097 秒 |
| 索引期间采样健康接口最大响应 | 2.95 毫秒 |

串行/并行交替各测两轮，同一 PDF 所有页的全文与页码一致：串行均值 **4.6392 秒**，
3 进程均值 **1.9705 秒**，解析约 **2.35 倍**提速（包括进程启动成本）。
实际检索返回 OLLAMA 来源与有效证据；短文档的本地语义切分也完成入库。
这是当前机器、当前模型和文档的结果；缓存重建与首次入库工作量不同，不能把二者比例当作所有文件的通用提速倍数。

可复现脚本：

```bash
# 主项目已有启动服务时，将 --api 改为 http://localhost:8000；脚本只新建专用验收知识库。
python scripts/knowledge_smoke.py --api http://127.0.0.1:8008 --source /absolute/path/sample.pdf --output /tmp/knowledge-smoke.json
python scripts/benchmark_document_parse.py --source /absolute/path/sample.pdf --output /tmp/pdf-parse.json
```

当前上传范围为 PDF、TXT 和 Markdown。Office 文件、通用图片理解和分布式任务与向量服务属于后续范围。
本次向量数据库继续使用本地 Chroma，没有迁移到其他数据库。

本地浏览器已实际完成两份文件选择、语义切分批量提交、后台状态自动更新及详情片段核对；应用控制台无警告或错误。

最终本地 Compose 部署已迁移到 `20261120_0008`，API/前端/数据库 healthy。经过 Nginx 的
两文件批量上传响应 0.0399 秒，140 页 PDF 首次入库 16.337 秒，同配置缓存重建 0.4355 秒；
检索与语义切分均完成。现有数据库容器和数据卷未重建，未自动重建或删除已有知识文档。
常规 Docker 全量构建受依赖下载速度影响，本机最终部署使用原有依赖镜像及新构建的 0.8.0 wheel/前端产物做增量镜像，
未变更依赖版本；标准 `docker compose up --build` 路径保留。
原始实测数据见 [验收 JSON](evidence/knowledge_0_8_0.json)。

## BGE-M3 切换验收（2026-11-20）

当前代码默认值、`.env.example`、本地 `.env`、Compose 和运行中 API 均为 `bge-m3:latest`。
保留 `EMBEDDING_BATCH_SIZE=32`、`EMBEDDING_CONCURRENCY=2`；`asyncio.TaskGroup` 提交批次，
缓存的 provider 使用共享 `Semaphore`，限制多个文档及查询合计在途请求数。模型实际运算由 Ollama 执行，
协程负责等待与并行提交请求。增加请求并发需要实测，不能直接推导为同比例的计算提速。

已将当前 3 份 READY 文档按原切分配置重建到 BGE 独立命名空间，全部恢复 READY 且不再要求重建；
逐份核对原始 SHA-256 与切分配置未变，两组知识库实际查询均返回有效引用。
相关 15 项测试、Ruff、Compose 配置及服务就绪检查通过。重建与检索证据见
[BGE 切换验收数据](evidence/bge_switch_20261120.json)。

## 清空后重新上传实测（2026-11-20）

按用户要求清空当前知识库全部上传内容、解析缓存、文档/片段记录和所有 Chroma 模型集合，
核对上述内容归零后，将原来 3 份文件按原切分配置重新上传；保留知识库与 ACL，
采购、审批、会话等其他表的记录数前后保持一致。重新入库后为 3 份 READY 文档、276 个片段和 276 条向量。

本次使用本地 BGE-M3，每批 32 条、并发 2。原文解析和向量缓存均未复用，模型已驻留内存。
140 页 PDF 上传接口响应 0.0318 秒；解析 1.8537 秒，切分 0.0030 秒，向量化 11.6511 秒，
写库 0.2613 秒，后台处理合计 13.7699 秒。其余两份 Markdown 后台处理分别为 0.3079 和 0.0609 秒。
从提交第一份文件到三份全部可检索（含排队和轮询）为 14.9748 秒。
逐文件配置、缓存统计、清理前后计数及检索验证见 [完整耗时记录](evidence/bge_clean_reupload_20261120.json)。


## SSE 实时进度（2026-11-20）

列表和详情已接入 `GET /api/v1/knowledge/collections/{collection_id}/events`，
详情通过 `document_id` 过滤。浏览器以带 Bearer 头的 `fetch` 流逐段解析 SSE，
不等待整个响应结束；每个知识库共用一个连接，可同时展示本批多份文件。
显示真实阶段、阶段/批次百分比、已用时间，以及“已处理 64 / 273 个片段”或写入计数。
片段计数包含缓存复用；已用时间每秒更新，百分比只随后端实际状态更新，不按时间模拟增长。
解析与单批推理期间计数可能暂时不变，工作动画与心跳维持等待反馈。

这是**最新状态快照流**，不是历史事件日志。首帧立即发送已提交状态，后续变化才发送；
服务端每 0.4 秒通过短数据库会话检查状态及账户/ACL，不加载片段正文，也不长时间占用池连接。
无变化时每 10 秒发送注释心跳；任务全部 READY/FAILED 后关闭，单次连接最多约 55 秒。
前端自动重连（退避 2～10 秒），重连重新验证 JWT 并读取最新状态，不重提上传或重建请求；
不支持通过 Last-Event-ID 补历史事件。服务端检测失权后发送 access_denied 并终止，前端清除文档显示。

连接打开后停止浏览器 HTTP 轮询；连接尚未打开或异常时每 1.5 秒自动刷新，
临时读取错误延后 4 秒重试。25 秒未收到任何数据会中止连接并重连。
切换知识库、离开页面或任务完成后关闭订阅并释放计时器；关闭页面不取消持久化后台任务。
Nginx 已关闭代理响应缓冲和缓存，并允许 120 秒读取超时。没有新增依赖、服务、表或迁移，
保持 BGE-M3、32 条/批、并发 2 和原索引队列。

实测在隔离数据库、独立向量目录中批量上传 140 页 PDF 和短 Markdown，使用真实本地 Ollama：

| 自上传开始 | 收到的 PDF 状态 |
|---|---|
| 0.0445 秒 | 首帧 PENDING；此时任务尚未完成 |
| 0.0528 秒 | 主动断开后重连收到最新快照 |
| 1.2801 秒 | PARSING |
| 3.3199 秒 | EMBEDDING，0 / 273 |
| 5.3732 秒 | EMBEDDING，64 / 273 |
| 8.2443 秒 | EMBEDDING，128 / 273 |
| 11.1177 秒 | EMBEDDING，192 / 273 |
| 13.5756 秒 | EMBEDDING，256 / 273 |
| 14.4828 秒 | WRITING，已生成 273 / 273 |
| 14.8906 秒 | READY |

PDF 后台实际处理为 13.5684 秒，其中向量化 11.2638 秒；没有复用向量缓存。
这些时间是本次机器/文档实测，SSE 改善等待反馈，不会将向量推理缩短到 3 秒以内。
原始快照到达时间、阶段及计数见 [真实流验收记录](evidence/knowledge_sse_20261120.json)。
可重复使用（会新建专用验收知识库，首次向量化时应使用独立数据库/Chroma 目录）：

```bash
python scripts/knowledge_sse_smoke.py --api http://127.0.0.1:8008 --source /absolute/path/sample.pdf --output /tmp/knowledge-sse.json
```

全量后端 **80 项**、前端 **20 项**测试通过，覆盖 UTF-8/换行边界、连接关闭前交付事件、
心跳、断线快照恢复、权限撤销、停止轮询、详情完成后刷新片段、卸载断连。
Ruff、ESLint、类型检查、前端构建通过。此次页面行为由 Vue 组件测试验证，未补充新的浏览器截图。
本地 API 与前端增量镜像已更新，三服务 healthy，Nginx 配置检查通过；
代理实测两个知识库的快照、文档过滤、未登录 401 均符合预期，原有 3 份文档/276 个片段仍为 READY。
见 [本地代理验收记录](evidence/knowledge_sse_proxy_20261120.json)。未清空或重建已有文档。
