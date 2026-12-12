import { mount } from "@vue/test-utils"
import { expect, it } from "vitest"
import { readyAnalysis } from "../analysisFixtures"
import AnalysisActivity from "./AnalysisActivity.vue"

it("updates the current stage, network activity and escaped streamed conclusion", async () => {
  const analysis = { ...readyAnalysis, status: "RUNNING" as const, current_agent: "supplier_agent" as const,
    outputs: { requirements_agent: readyAnalysis.outputs.requirements_agent },
    live_progress: { agent: "supplier_agent" as const, phase: "SEARCHING_SUPPLIER", preview: "", received_chars: 0 } }
  const wrapper = mount(AnalysisActivity, { props: { analysis, live: true } })
  expect(wrapper.text()).toContain("供应商背景调查阶段")
  expect(wrapper.text()).toContain("正在联网检索供应商公开资料")
  expect(wrapper.get("progress").attributes("value")).toBe("1")
  expect(wrapper.text()).toContain("上一阶段已完成 · 需求分析 Agent")
  await wrapper.setProps({ analysis: { ...analysis, live_progress: { ...analysis.live_progress,
    phase: "GENERATING", preview: "已记录公开来源 <script>alert(1)</script>", received_chars: 60 } } })
  expect(wrapper.text()).toContain("本地 Ollama 正在流式生成结论")
  expect(wrapper.text()).toContain("校验完成后写入正式报告")
  expect(wrapper.text()).toContain("已接收 60 个字符")
  expect(wrapper.find("script").exists()).toBe(false)
  wrapper.unmount()
})

it("shows the scheduled recovery while keeping the completed stages", async () => {
  const analysis = {
    ...readyAnalysis,
    status: "PENDING" as const,
    current_agent: "report_agent" as const,
    outputs: { requirements_agent: readyAnalysis.outputs.requirements_agent },
    live_progress: { phase: "WAITING_RETRY", agent: "report_agent" as const },
    recovery_attempts: 2,
    max_auto_retries: 3,
    retry_at: new Date(Date.now() + 5000).toISOString(),
    error_code: "ANALYSIS_INVALID_OUTPUT",
  }
  const wrapper = mount(AnalysisActivity, { props: { analysis, live: true } })
  expect(wrapper.text()).toContain("等待重试 · 报告生成")
  expect(wrapper.text()).toContain("从未完成阶段继续")
  expect(wrapper.text()).toContain("自动重试 2 / 3")
  expect(wrapper.text()).toContain("模型返回的结论未通过格式或证据校验")
  expect(wrapper.get("progress").attributes("value")).toBe("1")
  await wrapper.setProps({ analysis: { ...analysis, status: "RUNNING", retry_at: null } })
  expect(wrapper.text()).toContain("报告生成阶段")
  expect(wrapper.text()).not.toContain("等待重试")
  wrapper.unmount()
})
