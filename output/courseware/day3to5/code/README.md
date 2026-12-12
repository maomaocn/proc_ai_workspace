# 第3—5天后端课堂代码

与三份课堂逐字讲稿配套，每天4节，每节45分钟。第6天调优与结项执行表在第五天讲稿附录。
所有命令在本文件所在的 `code` 目录执行。这里是独立的教学实现，不需要复制到主项目，不连接其数据库。

## 先用这条路线

1. 使用已经准备好的 Python 3.12，先确认解释器与包属于同一环境。
2. 安装依赖，运行第3天脚本，看到15项通过。
3. 第4天确认本机Ollama和两个真实模型，完成入库、检索、生成；没有模型时明确切到实测回放。
4. 第5天运行MCP、LangGraph示例，再运行41项HTTP场景。
5. 学生每天只完成一个函数，答案、检查脚本都已包含。

```sh
python --version
python -c "import sys; print(sys.executable)"
python -m pip install -r requirements.txt
python run_http.py --day 3
python -m pytest tests -q
```

编写时版本：Python 3.12.0；其余精确版本见 requirements.txt。安装或导入失败时，先确认 `python -m pip --version` 与上面的解释器对应，不要混用另一套pip。
首次安装需要可用的包源和网络。演示服务只绑定127.0.0.1，演示数据不用于真实采购。

## 第3天：登录、权限、编辑、撤销重开、删除

```sh
python run_http.py --day 3
python -m pytest tests -q
python check_exercises.py --day 3 --answer
```

预期：15个真实HTTP场景通过；16个pytest用例通过；参考答案9/9。
HTTP脚本自行创建临时SQLite、选择空闲端口、启动Uvicorn、真正发请求并重启进程，退出后清理临时库。
它只停止自己创建的服务，不操作主项目。新结果写 `results/day3_last_run.json`。

手动课堂服务：

```sh
python -m uvicorn classroom_app:app --host 127.0.0.1 --port 8013
```

打开 `http://127.0.0.1:8013/docs`，这是接口文档演示，不涉及前端开发。
手动服务默认数据库 `classroom_v3.sqlite3`，与自动脚本临时库互相独立；ID不能混用。
停止服务在其终端按Ctrl+C。若端口占用，改为8014并同步修改访问地址，不终止不认识的进程。

五个人造账号：employee_a、employee_b、manager、finance、buyer，公开课堂密码均为 `ClassroomOnly2026!`。
A/B有申请权限，manager/finance有审批权限，buyer有模拟履约权限。

POST /login 请求：

```json
{"username":"employee_a","password":"ClassroomOnly2026!"}
```

保存本次响应的 access_token。在Swagger每个接口的 authorization 字段填写 `Bearer `加该Token（中间一个空格）。
这里使用Header依赖，没有Swagger全局Authorize按钮。切换身份要重新登录并替换该字段。
不要把Token发到作业、聊天或验证记录。

POST /purchases 使用 inputs/printer.json 的完整JSON，返回201、DRAFT、version0、total_budget35000.00。
记录返回id，后续路径中的 `{id}` 都替换为本次id。

PATCH /purchases/{id}：

```json
{
  "version": 0,
  "purchase": {
    "title": "课堂打印机采购",
    "category": "打印机",
    "item_description": "彩色A4打印扫描一体机",
    "quantity": 12,
    "unit_price_limit": "3500.00",
    "purpose": "研发部办公打印和合同扫描"
  }
}
```

成功后version1，total_budget42000.00；用version0再改返回409。B查询A的id返回403。
POST /purchases/{id}/cancel 发送 `{"version":1}`，返回CANCELLED、version2。
POST /purchases/{id}/reopen 发送 `{"version":2}`，返回DRAFT、version3。
DELETE /purchases/{id}?version=3 可单条软删除。
批量入口 POST /purchases/batch-delete：

```json
{"items":[{"id":"替换为第一条真实id","version":3},{"id":"替换为第二条真实id","version":0}]}
```

先创建第二条草稿并取得真实id再操作。整批检查本人、可删除状态和版本；任一失败整批回滚。
允许删除 DRAFT、CLOSED、CANCELLED、REJECTED、VOIDED；其他状态拒绝。
正常列表、详情不返回软删除记录，审计与历史仍在库内。

## 第4天：真实Ollama实验

需要本机Ollama服务已启动、模型已准备好；Python服务和Ollama是两种进程。

```sh
ollama list
```

应看到 `bge-m3:latest`、`qwen2.5:7b`。若没有，可在课前下载：

```sh
ollama pull bge-m3:latest
ollama pull qwen2.5:7b
```

模型下载需要网络、磁盘和时间，不能在课堂把下载过程当成检索失败。Ollama未启动时先启动本机应用/服务。
本例默认访问 http://127.0.0.1:11434，可通过 OLLAMA_BASE_URL 改地址；嵌入和生成模型分别由 OLLAMA_EMBED_MODEL、OLLAMA_CHAT_MODEL 指定。换嵌入模型后重建索引。

```sh
python rag_lab.py chunks --size 96 --overlap 24
python rag_lab.py build
python rag_lab.py query --question "采购申请需要说明用途吗？" --sources POLICY
python rag_lab.py answer --question "采购申请需要说明用途吗？" --sources POLICY
python rag_lab.py answer --question "采购用途？" --sources
python rag_lab.py query --question "PRIVATE-B-2026预算多少？" --user employee_a --sources PRIVATE_B
python rag_lab.py query --question "PRIVATE-B-2026预算多少？" --user employee_b --sources PRIVATE_B
python verify_rag.py
python check_exercises.py --day 4 --answer
```

预期：首建默认6个片段、bge-m3本次1024维；用途问题命中POLICY-C1/C2；空选择和A读取B私有资料为空；B可读取自己的私有资料；真实模型验证12项通过；参考答案5/5。
第一次模型加载可能较慢，脚本请求超时为120秒。失败时不降级到假向量。
实时运行时分数与文字可能不同，以事实支持、来源有效和访问范围为标准，不要求逐字一致。

每条命令都是独立进程，query/answer从 `data/index.json` 读取之前入库结果。查询不会自动重建。
索引是可检查的JSON向量文件，用精确扫描说明原理；不是Chroma，也不用于大规模性能结论。
TXT元数据由教师维护。本实验的--user是本地切换身份开关，不是可公开暴露的认证接口。
verify_rag新运行保存results/rag_last_run.json，不覆盖编写记录。
verify_rag使用临时输入副本测试改文档、改参数、重建失败保留，不修改随包原文。

没有模型或模型故障时：

```sh
python rag_lab.py replay
```

这只读取 `results/rag_authoring.json`，必须向学生说明是2026-12-07编写时的实测回放，而非现场调用。
文件包含实际模型、片段、配置、原始回答和检查范围。不用固定字符串冒充模型响应。

## 第5天：工具、工作流与两级审批

```sh
python mcp_demo.py
python graph_demo.py
python run_http.py --day 5
python check_exercises.py --day 5 --answer
```

预期：MCP列出一个只读工具并取得固定教学库存12台；数量0被拒绝。
LangGraph实际interrupt后同进程恢复为FINISHED。InMemorySaver不支持本例进程退出后的恢复。
HTTP真实执行41项，参考答案6/6。HTTP脚本不调用模型，报告标记TEACHING_RULE_REPORT。
第五天审批实验和第四天真实RAG分别验证；课堂没有把固定规则报告伪称为五阶段真实AI调查。

### 手动顺序：使用一条全新的草稿

以下使用Swagger填写Authorization。变量不是固定字符串：P是新建id，R是新报告id，M/F是提交响应里的经理/财务任务id。
version值以每步返回为准，下表从新建version0开始；若已编辑请读取当前值重做。
需要幂等的接口还要填写请求头 `Idempotency-Key`，长度至少8。不同新动作不同键，重试原动作沿用原键和原内容。

|顺序|身份与请求|请求体/键|观察|
|---|---|---|---|
|1|A POST /purchases|inputs/printer.json|P、version0、预算35000|
|2|A POST /purchases/P/report|{"version":0}|R，固定教学报告|
|3|A POST /purchases/P/submit|{"version":0,"report_id":"R替换为真实值"}；submit-001|APPROVING、version1、M/F|
|4|F POST /tasks/F/decision|{"version":1,"action":"APPROVE"}；early-finance|409，尚未轮到|
|5|M POST /tasks/M/decision|{"version":1,"action":"REJECT","comment":"不行"}；short-reject|400，理由不足5字|
|6|M POST /tasks/M/decision|{"version":1,"action":"APPROVE"}；manager-001|仍APPROVING、version2|
|7|A GET /notices|无|经理本级通过通知|
|8|F POST /tasks/F/decision|{"version":2,"action":"APPROVE"}；finance-001|APPROVED、version3|
|9|A GET /notices|无|两次决定各一条结果|
|10|A POST /purchases/P/void|{"version":3,"reason":"本次采购需求已经取消"}；void-0001|VOID_PENDING、version4，新的作废任务V|
|11|M POST /tasks/V/decision|{"version":4,"action":"APPROVE"}；void-decision|VOIDED、version5|
|12|A DELETE /purchases/P?version=5|无|软删除成功|

作废不通过则恢复APPROVED，不等于采购REJECTED。作废待审不能下单；已下单不走这个未下单作废入口。
另建批准申请，以buyer模拟 /fulfill/order、receive、close，每次使用最新version和新的幂等键。不会对外下单或付款。

### 进度查询与站内信

先A GET /purchases获取本人候选，再A POST /progress/turns拿T。
A POST /progress/turns/T/confirm：`{"purchase_id":"替换为P"}`，确认后只读锁定。
同一轮改为另一个id返回409；再次查询须POST /progress/turns建新一轮。
A POST /progress/turns/T/remind：`{"send":false}` 只预览，`{"send":true}` 才发送。
仅当前有效待办可催办，同轮同任务重放不重复生成。用manager GET /notices检查收件箱未读数。
GET /notices只查本人，POST /notices/{event}/read只允许本人标记。演示前后计数时先记基线，别假定手动库是全新空库。

## 学生练习

只改 student_rules.py 的当天函数，其他函数留到对应天，不要用--answer假装自己的提交通过。

```sh
python check_exercises.py --day 3
python check_exercises.py --day 4
python check_exercises.py --day 5
```

起步文件故意抛NotImplementedError，未填写时失败是正常现象。
完整答案在answers/rules.py，教师讲评加--answer。每日题目、输入、判分与完整讲评见逐字讲稿。

## 第6天调优起点

```sh
python tune_rag.py
```

真实调用嵌入模型，以96/24、64/16各跑4道固定检索检查，输出 `results/tuning_last_run.json`。
只测检索命中/权限和检索耗时，不测生成回答质量。编写时两组均4/4，不据此宣布普遍最优。
正式项目回归、并发、PostgreSQL检查点恢复与端到端真实分析另按第五天附录逐项验收。

## 目录与差异

- schemas.py：沿用第2天采购输入校验与Decimal预算。
- core.py：表模型、认证、权限、版本CAS、生命周期、删除、幂等。
- classroom_app.py：HTTP路由与请求事务；workflow.py：报告、审批、通知、查询锁定。
- rag_lab.py：真Ollama嵌入/生成、持久索引、权限过滤；verify_rag.py：12场景。
- mcp_demo.py/graph_demo.py：真实协议与真实图的独立最小例子。
- run_http.py/tests：真实HTTP与规则反例。results：编写实测和后续运行记录。

正式项目是异步SQLAlchemy/PostgreSQL、正式JWT与Argon2、数据库RBAC、Chroma、持久工作流、完整分析与证据。
课堂是同步SQLite、PBKDF2与不透明Token、固定教学身份、JSON向量索引、独立演示图与固定规则报告。
课堂枚举APPROVING对应教学“审批中”，正式项目使用WAITING_APPROVAL等实际枚举，不直接复制替换。
本包验证顺序幂等重放与本地数据库重启，不包含高并发压测、真实供应商调查、真实付款或正式部署验收。

## 排障顺序

|现象|先检查|处理|
|---|---|---|
|ModuleNotFoundError|python解释器与pip位置|同一Python执行-m pip install -r requirements.txt|
|端口占用|当前启动日志|手动换端口并同步URL；自动脚本自行选端口|
|401|是否带Bearer及当前有效Token|重新登录并替换，不把Token写进报告|
|403|账号、功能权限、对象归属|改正确身份与对象，不绕过校验|
|409|当前version、状态、轮次、报告、幂等内容|GET最新记录后按允许路径操作，不盲目重试|
|Ollama连接失败|服务与地址|先启动服务；也可明确使用回放|
|模型不存在|ollama list|课前准备所需模型，不造假输出|
|模型输出解析失败|原始输出与模型格式支持|保留失败原文、检查配置再重试，不吞错|
|手动查不到自动脚本id|库与URL|自动脚本临时库已清理；手动从新建id开始|
