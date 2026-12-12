> 当前部署已在2026-11-25按用户要求合并为单库。唯一入口http://127.0.0.1:5173，业务库enterprise_ai_agent_hub；下文独立TEST端口/启动方式仅保留为历史记录，不再适用。请使用[当前操作手册](../../enterprise_ai_agent_hub_spec/docs/PROCUREMENT_DEMO.md)和scripts/setup_procurement_demo.py。compose.procurement-test.yaml现为同一主项目的兼容入口，不会创建第二个库。

# 采购全流程测试资料（TEST）

所有供应商、价格、资质、产品和条款均为虚构测试数据。不得用于真实采购或付款。

## 本次已准备的入口

- [从空演练会话开始](http://127.0.0.1:5175/assistant/bc4b4141-0ee0-4226-b1ab-67853e4624bd)：已选择8份测试资料所属知识库，尚未创建你的新测试申请。
- [查看已跑通的闭环案例](http://127.0.0.1:5175/procurements/9b1ad3e4-1f2d-485a-9324-38f00529a6c1)：已完成两级审批及模拟下单、收货、关闭。
- 原环境“我的知识库 → 办公用品类 → TEST采购全流程演练资料”保持个人私有；共8份文件、13个片段，检索已验证。

以上ID对应2026-11-24本机准备结果；如重建数据库，读取 `output/test-data/test-environment.json` 中的新入口。

- 正常工作环境：http://127.0.0.1:5174 ，只添加个人私有测试知识库。
- 独立演练环境：http://127.0.0.1:5175 ，独立数据库、文件、向量库和Cookie，使用DEMO报价。
- 演练账号：employee（申请）、manager（部门审批）、approver（财务审批）、procurement（模拟履约）、admin（管理）。初始密码均为本地公开演示密码 `DemoPass123!`。
- 默认使用确定性MOCK分析，本地Ollama bge-m3负责文件向量化；所有数据均标TEST。主环境原有模型与联网设置不变。

## 包含内容

`knowledge/` 中8份UTF-8 Markdown可直接上传；`dataset.json`为库存和结构化报价配套数据；`manifest.json`用于校验文件完整性。
完整步骤与可复制输入见 `knowledge/07_可复制输入与操作步骤.md`。

## 首次构建与导入

```sh
docker compose -f compose.procurement-test.yaml build
docker compose -f compose.procurement-test.yaml up -d --wait
python scripts/setup_procurement_flow_test.py --verify-flow
```

运行脚本的Python需已安装后端依赖（包括httpx）。结构化数据导入器会检查服务名及test环境，拒绝向正常工作环境写入库存、供应商或报价。
仅补导入个人知识库文件可使用 `python scripts/setup_procurement_flow_test.py --api-base http://127.0.0.1:5173/api --knowledge-only`，此模式不写库存或报价、不公开资料。
文件按SHA去重；已有测试库存、供应商和报价保留，不自动覆盖用户调整过的数据。`--verify-flow`每次会新增一个明确标注TEST的闭环验收案例。

## 重启已有测试环境

在项目根目录执行：

```sh
docker compose -f compose.procurement-test.yaml up -d --wait
```

模型质量测试可设置 `TEST_MODEL_PROVIDER=ollama` 后执行上述命令重启独立测试API；虚构报价仍必须保持测试模式。切换模型后需按页面提示重新生成分析报告。

上传后的供应商档案现在需要采购员确认关联后才进入三家名单。文档页可查看提取状态并授权指定采购员READ；采购员在“供应商与报价”核对，真实源需另行核对有效报价。
`--verify-flow`仅在校验通过的独立环境中确认本包固定虚构夹具；`--knowledge-only`保持仅导入，不确认或写入正式供应商。

不要使用 `down -v` 清空已保留的演练记录。停止演练可用 `docker compose -f compose.procurement-test.yaml stop`。
