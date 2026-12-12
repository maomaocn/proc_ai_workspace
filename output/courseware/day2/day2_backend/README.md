# 第二天课堂代码包：采购草稿接口

配套《第二天课堂逐字讲稿》，4 节 × 45 分钟，只讲后端。先认识请求，再校验输入、计算预算、持久化，最后创建与查询自己的草稿。

完整应用可直接运行；只有 student_budget.py 是明确留给学生的练习起步文件，完整答案也已提供。

## 1. 使用已有 Python 环境

已验证 Python 3.12.0。建议使用已有 Python 3.12 环境，例如已配置好的项目 Conda 环境。在解压后的本目录执行：

```bash
python --version
python -m pip install -r requirements.txt
python lesson_demo.py
python -m pytest
python check_exercise.py --answer
```

若本机命令叫 python3，将以上所有 python 统一替换为 python3。安装和启动使用同一个解释器。依赖已安装时跳过安装。此代码不要求启动主项目，不需要 Docker、PostgreSQL、模型服务或真实账号。

lesson_demo.py 会创建临时独立 SQLite 文件，选择本机空闲端口，启动自己的 Uvicorn 子进程，通过真实 HTTP 执行 14 个场景，再停止、重启该子进程验证同库读取。它只停止自己创建的进程，结束后清理临时数据库，不修改主项目业务数据。结果默认写入 results/last_run.json；编写时的记录保留在 results/authoring_run.json。

## 2. 第一节：最小路由

```bash
python -m uvicorn hello_api:app --host 127.0.0.1 --port 8011
```

打开 http://127.0.0.1:8011/docs，依次执行：

1. GET /healthz：200，响应 `{"status":"ok"}`。
2. GET /hello/{name}：name 填小林、repeat 填 2；200，响应 `{"name":"小林","repeat":2,"message":"你好，小林"}`。repeat 只展示参数读取，不重复问候。
3. repeat 填 abc：422。此最小示例使用 FastAPI 默认校验错误响应。

在本次启动的终端按 Ctrl+C 停止。端口占用时换空闲端口，访问地址也同步修改，不要结束不认识的进程。

## 3. 第二至四节：创建和查询

```bash
python -m uvicorn classroom_app:app --host 127.0.0.1 --port 8012
```

打开 http://127.0.0.1:8012/docs。

1. GET /healthz 应返回 `{"status":"ok","mode":"classroom","identity":"simulated"}`。
2. POST /api/v1/procurements：点击 Try it out；x-demo-user 填 employee_a；请求体复制 inputs/printer.json 的全部内容。预期 201，quantity=10、total_budget="35000.00"、status="DRAFT"、version=0、requester_id="employee_a"。保存本次返回的 id。
3. GET /api/v1/procurements/{purchase_id}：填上一步 id，身份仍为 employee_a，预期 200。
4. 同一个 id，只把身份改为 employee_b，预期 403。
5. GET /api/v1/procurements：身份 employee_b，没有手动创建 B 记录时，items=[]、total=0。身份 employee_a 可读取 A 自己的记录。
6. 使用 inputs/exercise_12.json 创建：预期 201，total_budget="33600.00"。
7. 保留其他字段，每次只改一个：quantity=0、purpose 纯空白、unit_price_limit="1.001"、quantity=true，或额外添加 requester_id，均预期 400。

完整应用主动将输入校验异常映射为 400，并提供 error.code/message/details；与 hello_api 默认 422 的区别是异常处理配置，不是框架不一致。

手动服务默认数据库为本目录 classroom.sqlite3，停止后保留。重启同一个服务、使用相同数据库与身份，可再次读取原 id。一键演示使用另一套临时库，不能到手动服务里查它的记录。手动反复 POST 会新增多条草稿，当前代码未实现创建幂等键。不要把累计列表数量与自动演示的固定 total=3 混用。

## 4. 学生练习与验收

修改 student_budget.py，完成 calculate_budget(quantity, unit_price)。要求合法输入返回两位小数文本，非法输入抛出 ValueError。数量须为严格正整数且不超过 100000；单价须为有限正十进制字符串，最多两位小数；单价与总额不得超过 999999999999.99。

```bash
python check_exercise.py
python check_exercise.py --answer
```

第一条检查学生自己的函数；起步文件尚未完成时会明确报未完成。第二条使用 answers/budget.py 完整答案，已验证 8/8。检查器覆盖正常输入、换题、小额精度、零数量、布尔数量、NaN、三位小数和负金额。

课后交付：预算函数及检查输出；12×2800 的创建与读取记录；B 读取 A 记录的 403 与原因说明。没有运行环境时可以依据随包实测记录写请求设计，注明并非本人运行。

## 5. 文件导航

| 文件 | 职责 |
|---|---|
| hello_api.py | 最小应用和路径/查询参数 |
| schemas.py | 输入与输出 Schema、文本清理、预算重算 |
| database.py | SQLite Engine、Session 工厂与 Base |
| models.py | purchases 表及约束，金额用整数分保存 |
| services.py | 构造 DRAFT、归属检查、输出金额转换 |
| classroom_app.py | 路由、依赖、事务和错误响应 |
| inputs/*.json | 两份可直接使用的请求体 |
| lesson_demo.py | 自动启动服务并进行真实 HTTP 演示 |
| tests/ | 20 项自动化测试 |
| student_budget.py | 学生练习起步 |
| answers/budget.py | 完整参考答案 |
| check_exercise.py | 8 项练习检查 |
| results/authoring_run.json | 编写时实际执行的 HTTP 记录 |
| 验证记录.txt | 版本、验证范围及结果 |

## 6. 与真实项目的对应关系

从真实项目根目录查找：

- backend/app/schemas/procurement.py → PurchaseRequestCreate：输入与预算校验。
- backend/app/api/v1/procurements.py → create_procurement：请求接入与提交。
- backend/app/services/procurement.py → ProcurementService.new_draft：业务对象。
- backend/app/models/procurement.py → PurchaseRequest：正式数据模型。

课堂版使用同步 Session、普通 def 路由、SQLite 整数分、create_all 新库。主项目使用 AsyncSession、PostgreSQL Numeric、正式身份与权限、Alembic 迁移。create_all 不会把已有表自动迁移到新结构。

X-Demo-User 仅在人造 employee_a / employee_b 之间切换，任何调用者都可伪装，不是认证机制。这里只在 127.0.0.1 演示归属校验，不应用作正式鉴权。

本课实现创建、列表与详情查询，没有实现编辑、删除、审批、撤销、作废、通知、模型调用、支付、生产部署或创建幂等。代码包测试通过也不代表主项目全量测试通过。

## 7. 现场问题

- ModuleNotFoundError：在本目录运行，确认安装和运行使用同一个 Python。
- 安装无法联网：使用已经装好依赖的既有环境，或先照随包实测记录授课；依赖准备不应占用授课主体时间。
- Port in use：换空闲端口，地址同步修改；一键演示自动找空闲端口。
- 读取不到原记录：先核对身份、服务地址、数据库路径，特别注意手动库与演示临时库隔离。
- 测试有 DeprecationWarning：本次记录到一条 Starlette/AnyIO 的兼容性弃用警告；20 项测试仍全部通过，详见验证记录。
