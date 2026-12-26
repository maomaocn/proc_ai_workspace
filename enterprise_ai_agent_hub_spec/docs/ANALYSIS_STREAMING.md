# 采购分析实时阶段与模型流（2026-11-21）

“生成采购分析报告”按钮下方和页面上方五阶段区同时展示当前阶段、完成数、耗时和连接状态。
供应商阶段还区分联网检索、价格阶段的商品页抓取、本地模型生成、结论校验。
当前阶段无可展示片段时，展示上一阶段已校验的摘要；不模拟逐字输出。

后端专业 Agent 改用 LangChain `agent.astream(stream_mode=["messages", "values"])`，
ChatOllama 明确启用流式调用（`disable_streaming=False`），其原生请求使用 `stream=true`。
流式结构化工具参数只抽取 summary/findings，最多1800字符、每0.75秒保存一次最新预览。
不向页面展示原始工具 JSON、私有推理内容或完整内部证据。未知引用和非法候选继续被完整结构化校验拒绝。

`procurement_analyses.live_progress` 保存最新阶段、预览、接收字符数；增量迁移 `20261121_0011`。
已有认证的分析 SSE 每0.5秒检查变化，断线重连读取最新快照，刷新不会重复发起模型任务。
权限沿用报告 ACL，每次 SSE 查询重新核对，不把预览写到技术角色可见的 AgentEvent 日志。
只有完整五阶段 READY 的正式报告可随申请提交，预览不能作为审批依据。

Ollama 的原生工具解析可能在完成一组参数后才返回，尤其是结构化结论；
这种情况下阶段、耗时及网络活动会持续更新，结论可能整段出现。不能通过前端延迟播放文字冒充模型增量。
SSE 提供等待反馈，不缩短模型本身推理时间。

自动化验证：后端119项、前端43项；新增真实 LangChain 分块工具参数测试、
半截 JSON/多字节文本聚合、隐藏内容过滤、阶段切换、结论预览转义与上一阶段摘要展示测试。
代码入口：`backend/app/analysis/{streaming,specialists,runtime}.py`、
`frontend/src/components/{AnalysisActivity,AnalysisStages}.vue`。
官方接口：[LangChain 流式输出](https://docs.langchain.com/oss/python/langchain/streaming)。
