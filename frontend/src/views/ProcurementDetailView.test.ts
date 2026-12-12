import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { api, ApiError } from "../api/client"
import type { Procurement } from "../api/types"
import { auth } from "../auth/store"
import ProcurementDetailView from "./ProcurementDetailView.vue"
import { readyAnalysis, sampleCandidate, sampleReport } from "../analysisFixtures"

afterEach(() => vi.unstubAllGlobals())

vi.mock("vue-router", () => ({
  useRoute: () => ({ params: { requestId: "request-1" } }),
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error {
    constructor(message: string, public status: number, public code: string, public requestId?: string) { super(message) }
  },
  api: {
    procurement: vi.fn(),
    updateProcurement: vi.fn(),
    buildProcurementPlan: vi.fn(),
    approvalPreview: vi.fn(),
    submitProcurement: vi.fn(),
    cancelProcurement: vi.fn(),
    transitionFulfillment: vi.fn(),
    latestAnalysis: vi.fn(),
    startAnalysis: vi.fn(),
    analysisEvents: vi.fn(),
  },
}))

const approved = {
  id: "request-1",
  requester_id: "employee-1",
  requester: { id: "employee-1", username: "employee" },
  title: "研发笔记本采购",
  category: "笔记本电脑",
  item_description: "研发办公笔记本",
  quantity: 10,
  unit_price_limit: "6000.00",
  total_budget: "60000.00",
  purpose: "研发办公",
  priority: "NORMAL",
  notes: null,
  status: "APPROVED",
  version: 3,
  linked_run_id: "run-1",
  candidates: [],
  approval_tasks: [],
  workflow_run: null,
  audit_events: [],
  created_at: "2026-10-22T00:00:00Z",
  updated_at: "2026-10-22T00:00:00Z",
} satisfies Procurement

describe("ProcurementDetailView fulfillment", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    auth.state.user = {
      id: "procurement-1",
      username: "procurement",
      department: { id: "department-1", name: "采购部" },
      roles: ["EMPLOYEE", "PROCUREMENT"],
      is_active: true,
      created_at: "2026-10-22T00:00:00Z",
    }
    auth.state.initialized = true
    vi.mocked(api.procurement)
      .mockResolvedValueOnce(approved)
      .mockResolvedValue({ ...approved, status: "ORDERED", version: 4 })
    vi.mocked(api.transitionFulfillment).mockResolvedValue({
      request_id: "request-1",
      previous_status: "APPROVED",
      purchase_status: "ORDERED",
      version: 4,
      audit_event_id: "audit-1",
      source: "DEMO",
      idempotent_replay: false,
    })
  })

  it("requires explicit confirmation and advances only to the next demo state", async () => {
    const wrapper = mount(ProcurementDetailView, {
      global: {
        stubs: {
          RouterLink: true,
          MoneyDisplay: true,
          SourceCitation: true,
          Teleport: true,
        },
      },
    })
    await flushPromises()

    expect(wrapper.text()).toContain("本地模拟状态")
    const open = wrapper.findAll("button").find(button => button.text().includes("确认模拟下单"))
    await open?.trigger("click")
    expect(api.transitionFulfillment).not.toHaveBeenCalled()

    const confirm = wrapper.findAll("button").find(
      button => button.text().includes("确认模拟操作"),
    )
    await confirm?.trigger("click")
    await flushPromises()

    expect(api.transitionFulfillment).toHaveBeenCalledTimes(1)
    expect(api.transitionFulfillment).toHaveBeenCalledWith(
      "request-1",
      "ORDERED",
      3,
      null,
      expect.stringMatching(/^[0-9a-f-]{36}$/),
    )
    expect(wrapper.text()).toContain("模拟履约状态已更新为 ORDERED")
  })
})

it("requires the current report and employee review before submitting its exact version", async () => {
  auth.state.user = { id: "employee-1", username: "employee", roles: ["EMPLOYEE"], department: { id: "d1", name: "研发部" }, is_active: true, created_at: "" }
  const draft: Procurement = { ...approved, status: "DRAFT", version: 1, candidates: [sampleCandidate] }
  vi.mocked(api.procurement).mockReset().mockResolvedValue(draft)
  vi.mocked(api.latestAnalysis).mockResolvedValue(null)
  const wrapper = mount(ProcurementDetailView, { global: { stubs: { RouterLink: true, Teleport: true } } })
  await flushPromises()
  const submit = () => wrapper.findAll("button").find(b => b.text() === "提交审批")!
  expect(submit().attributes("disabled")).toBeDefined()
  vi.mocked(api.startAnalysis).mockResolvedValue(readyAnalysis)
  vi.mocked(api.latestAnalysis).mockResolvedValue(readyAnalysis)
  const generate = wrapper.findAll("button").find(b => b.text().includes("生成采购分析报告"))!
  await generate.trigger("click")
  await flushPromises()
  expect(api.startAnalysis).toHaveBeenCalledWith("request-1", 1, expect.objectContaining({ market_urls: [], supplier_names: [] }))
  expect(wrapper.text()).toContain("采购分析报告 · 第 1 版")
  vi.mocked(api.approvalPreview).mockResolvedValue({ request_id: "request-1", total_budget: "60000.00", stages: [] })
  await submit().trigger("click")
  await flushPromises()
  const confirm = () => wrapper.findAll("button").find(b => b.text() === "确认提交")!
  expect(confirm().attributes("disabled")).toBeDefined()
  await wrapper.find(".report-review-confirmation input").setValue(true)
  vi.mocked(api.procurement).mockResolvedValue({ ...draft, status: "PENDING_APPROVAL", version: 2, submitted_report: sampleReport })
  vi.mocked(api.submitProcurement).mockResolvedValue({ request_id: "request-1", purchase_status: "PENDING_APPROVAL", version: 2, run: { id: "w1", request_id: "request-1", graph_thread_id: "thread", status: "WAITING_APPROVAL", started_at: "", finished_at: null, error_code: null, model_provider: "mock" }, approval_tasks: [] })
  await confirm().trigger("click")
  await flushPromises()
  expect(api.submitProcurement).toHaveBeenCalledWith("request-1", 1, expect.any(String), "analysis-1")
  expect(wrapper.text()).toContain("随申请提交的报告版本")
  wrapper.unmount()
})

it("shows the retry count and lets the applicant regenerate a failed report from the progress card", async () => {
  auth.state.user = { id: "employee-1", username: "employee", roles: ["EMPLOYEE"], department: { id: "d1", name: "研发部" }, is_active: true, created_at: "" }
  vi.mocked(api.procurement).mockReset().mockResolvedValue({ ...approved, status: "DRAFT", version: 1 })
  vi.mocked(api.latestAnalysis).mockResolvedValue({
    ...readyAnalysis, status: "FAILED", current_agent: "supplier_agent", error_code: "ANALYSIS_AGENT_FAILED",
    report: null, recovery_attempts: 0, max_auto_retries: 3,
    outputs: { requirements_agent: readyAnalysis.outputs.requirements_agent },
  })
  const wrapper = mount(ProcurementDetailView, { global: { stubs: { RouterLink: true, Teleport: true } } })
  await flushPromises()

  const failed = wrapper.get(".analysis-failure")
  expect(failed.text()).toContain("自动重试 0 / 3")
  expect(failed.text()).toContain("本次失败未安排自动重试")
  vi.mocked(api.startAnalysis).mockClear().mockResolvedValue({ ...readyAnalysis, report_version: 2 })
  await failed.get("button").trigger("click")
  await flushPromises()
  expect(api.startAnalysis).toHaveBeenCalledExactlyOnceWith("request-1", 1, {
    market_query: undefined, market_urls: [], supplier_names: [],
  })
  expect(wrapper.find(".analysis-failure").exists()).toBe(false)
  wrapper.unmount()
})

async function openReviewedSubmission() {
  auth.state.user = { id: 'employee-1', username: 'employee', roles: ['EMPLOYEE'], department: { id: 'd1', name: '研发部' }, is_active: true, created_at: '' }
  vi.mocked(api.procurement).mockReset().mockResolvedValue({ ...approved, status: 'DRAFT', version: 1, candidates: [sampleCandidate] })
  vi.mocked(api.latestAnalysis).mockResolvedValue(readyAnalysis)
  vi.mocked(api.approvalPreview).mockResolvedValue({ request_id: 'request-1', total_budget: '60000.00', stages: [] })
  const wrapper = mount(ProcurementDetailView, { attachTo: document.body, global: { stubs: { RouterLink: true } } })
  await flushPromises()
  await wrapper.findAll('button').find(button => button.text() === '提交审批')!.trigger('click')
  await flushPromises()
  const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
  const checkbox = dialog.querySelector<HTMLInputElement>('.report-review-confirmation input')!
  checkbox.checked = true
  checkbox.dispatchEvent(new Event('change', { bubbles: true }))
  await flushPromises()
  return { wrapper, dialog }
}

it.each([
  new ApiError('报价、库存、供应商资料或制度已变化，请重新生成报告', 409, 'ANALYSIS_STALE', 'request-409'),
  new ApiError('采购草稿版本冲突，请刷新后重试', 409, 'STATE_CONFLICT', 'request-version'),
])('shows the server conflict reason in a foreground error dialog', async failure => {
  const { wrapper, dialog } = await openReviewedSubmission()
  vi.mocked(api.submitProcurement).mockRejectedValueOnce(failure)
  dialog.querySelectorAll<HTMLButtonElement>('button')[1]!.click()
  await flushPromises()
  const alert = document.querySelector<HTMLElement>('[role="alertdialog"]')!
  expect(alert.textContent).toContain('提交审批失败')
  expect(alert.textContent).toContain(failure.message)
  expect(alert.textContent).toContain(failure.requestId)
  expect(document.querySelector('[role="dialog"]')).toBeNull()
  expect(document.activeElement?.getAttribute('aria-label')).toBe('关闭错误提示')
  alert.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await flushPromises()
  expect(document.querySelector('[role="alertdialog"]')).toBeNull()
  expect(wrapper.get('.inline-error').text()).toBe(failure.message)
  expect(document.activeElement).toBe(wrapper.get('.inline-error').element)
  wrapper.unmount()
})

it('submits over HTTP and keeps the same UUID when retrying a network failure', async () => {
  vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
  const { wrapper, dialog } = await openReviewedSubmission()
  vi.mocked(api.submitProcurement).mockClear().mockRejectedValue(new Error('offline'))
  dialog.querySelectorAll<HTMLButtonElement>('button')[1]!.click()
  await flushPromises()
  expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain('请检查网络及申请状态后重试')
  const key = vi.mocked(api.submitProcurement).mock.calls[0]![2]
  expect(key).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
  document.querySelector<HTMLButtonElement>('[role="alertdialog"] .primary-button')!.click()
  await flushPromises()
  await wrapper.findAll('button').find(button => button.text() === '提交审批')!.trigger('click')
  await flushPromises()
  const checkbox = document.querySelector<HTMLInputElement>('.report-review-confirmation input')!
  checkbox.checked = true; checkbox.dispatchEvent(new Event('change', { bubbles: true }))
  await flushPromises()
  document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')[1]!.click()
  await flushPromises()
  expect(vi.mocked(api.submitProcurement).mock.calls[1]![2]).toBe(key)
  wrapper.unmount()
})

it('leaves the submission dialog and shows an error when generating the key fails', async () => {
  vi.stubGlobal('crypto', {
    getRandomValues() { throw new Error('Random values unavailable') },
  })
  const { wrapper, dialog } = await openReviewedSubmission()
  vi.mocked(api.submitProcurement).mockClear()
  dialog.querySelectorAll<HTMLButtonElement>('button')[1]!.click()
  await flushPromises()

  expect(api.submitProcurement).not.toHaveBeenCalled()
  expect(document.querySelector('[role="dialog"]')).toBeNull()
  expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain('提交审批失败')
  expect(wrapper.findAll('button').find(button => button.text() === '提交审批')?.attributes('disabled')).toBeUndefined()
  wrapper.unmount()
})
