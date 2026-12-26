# 页面实操：流式分析、真实来源与附报告提交

2026-11-21 使用 Chrome 页面和员工账号实际完成新建、保存、填写公开检索条件、生成报告、
核对报告及确认提交。业务写操作通过页面按钮完成；提交后停在部门负责人待审批，未代替审批人作出决定。

[打开本次申请](http://localhost:5173/procurements/8dc6b5f5-7517-4abc-acd5-7a0f2e2ac33d)

- 申请：页面实操验收：Apple 70W适配器采购 20261121。
- 商品：Apple 70W电源适配器 MKFP4CH/A，数量2，单价上限499元，预算998元。
- 官网当时标价：CNY449.00；两件后端合计898.00，预算余量100.00。
- 真实来源：[Apple中国官网具体商品页](https://www.apple.com.cn/shop/product/mkfp4ch/a)，报告保存型号、币种、抓取时间和网页链接。
- 报告：第2版，五个专业 Agent 的摘要已分别核对，价格分析包含实际单价、总额及差额。
- 提交状态：PENDING_APPROVAL（审批中），第1级 manager / PENDING（待审）。
- 通过审批人只读接口核对：收到的完整报告与员工提交的冻结快照一致。

供应商联网查询确实执行，部分搜索结果与工商/司法核验关联不足，不能认定主体已核实。
报告保留背景资料缺项、统一社会信用代码、税运、交付与可供数量等待核验事项。
真实商品网页标价是价格证据，不能替代供应商的正式履约承诺。
本次未触发真实外部下单或付款。

## 当前阶段显示

按钮下方实时显示当前阶段、联网/生成状态、完成数、已用时间及上一阶段已校验摘要。
原生 Ollama 开启流式调用；有可展示的结构化结论片段时显示待校验预览。
部分工具结论整段返回时保留真实阶段反馈，不伪造逐字播放。
中途实际刷新过页面，同一后台作业继续执行。

![供应商联网调查进行中](evidence/ui_procurement_20261121/01-supplier-live.png)

## 报告与真实报价

![第2版报告、真实报价及预算对照](evidence/ui_procurement_20261121/03-final-report.png)

![官网市场标价、抓取时间和原始来源](evidence/ui_procurement_20261121/04-market-sources.png)

[导出的第2版报告](evidence/ui_procurement_20261121/采购分析报告-第2版.md)

## 随报告提交审批

![勾选已核对第2版报告](evidence/ui_procurement_20261121/05-report-review.png)

![申请已提交并保留第2版报告](evidence/ui_procurement_20261121/06-submitted-header.png)

![部门负责人待审批](evidence/ui_procurement_20261121/07-approval-pending.png)

[提交及冻结报告核对记录](evidence/ui_procurement_20261121/submitted-evidence.json) ·
[真实阶段与流事件](evidence/ui_procurement_20261121/stream-events.json)
