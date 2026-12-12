import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { api } from "../api/client"
import ApprovalDetailView from "./ApprovalDetailView.vue"

enableAutoUnmount(afterEach)
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); document.body.innerHTML = "" })

vi.mock("vue-router", () => ({
  useRoute: () => ({ params: { taskId: "task-1" } }),
}))

vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error {},
  api: {
    approvalTask: vi.fn(),
    decideApproval: vi.fn(),
  },
}))

const detail = {
  task: {
    id: "task-1",
    request_id: "request-1",
    stage: 1,
    approver_role: "APPROVER",
    assignee_id: "user-1",
    assignee: { id: "user-1", username: "manager" },
    status: "PENDING" as const,
    decision_comment: null,
    decided_at: null,
    created_at: "2026-10-22T00:00:00Z",
    updated_at: "2026-10-22T00:00:00Z",
    decisions: [],
  },
  procurement: {
    id: "request-1",
    requester_id: "employee-1",
    requester: { id: "employee-1", username: "employee" },
    title: "研发笔记本采购",
    category: "笔记本电脑",
    item_description: "开发设备",
    quantity: 2,
    unit_price_limit: "8000.00",
    total_budget: "16000.00",
    purpose: "研发",
    priority: "NORMAL" as const,
    notes: null,
    status: "PENDING_APPROVAL" as const,
    version: 2,
    linked_run_id: "run-1",
    candidates: [{
      id: "candidate-1",
      sku: "LAPTOP-001",
      model: "ThinkBook Demo",
      supplier_name: "演示供应商",
      quantity: 2,
      unit_price: "7000.00",
      total_price: "14000.00",
      source_type: "DEMO" as const,
    }],
    created_at: "2026-10-22T00:00:00Z",
    updated_at: "2026-10-22T00:00:00Z",
  },
  approval_chain: [],
}

describe("ApprovalDetailView", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.approvalTask).mockResolvedValue(detail)
    vi.mocked(api.decideApproval).mockResolvedValue({
      task_id: "task-1",
      task_status: "APPROVED",
      purchase_status: "PENDING_APPROVAL",
      decision_id: "decision-1",
      workflow_run_id: "run-1",
      next_task_id: "task-2",
      idempotent_replay: false,
    })
    vi.spyOn(window, "confirm").mockReturnValue(true)
  })

  it("requires a reason before rejecting", async () => {
    const wrapper = mount(ApprovalDetailView, {
      attachTo: document.body,
      global: { stubs: { RouterLink: true, MoneyDisplay: true } },
    })
    await flushPromises()
    vi.useFakeTimers()

    const reject = wrapper.findAll("button").find(button => button.text().includes("驳回"))
    await reject?.trigger("click")

    expect(document.body.querySelector('[role="alert"]')?.textContent).toContain("驳回理由至少需要 5 个字符")
    expect(wrapper.find('.inline-error').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('textarea').element)
    expect(wrapper.get('textarea').attributes('aria-invalid')).toBe('true')
    expect(window.confirm).not.toHaveBeenCalled()
    expect(api.decideApproval).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1000)
    expect(document.body.querySelector('[role="alert"]')).toBeNull()
  })

  it("restarts the flash duration on repeated validation and supports closing it", async () => {
    const wrapper = mount(ApprovalDetailView, {
      global: { stubs: { RouterLink: true, MoneyDisplay: true } },
    })
    await flushPromises()
    vi.useFakeTimers()
    await wrapper.get('textarea').setValue('  四个字符  ')
    const reject = wrapper.findAll('button').find(button => button.text() === '驳回')!
    await reject.trigger('click')
    await vi.advanceTimersByTimeAsync(500)
    await wrapper.findAll('button').find(button => button.text() === '驳回')!.trigger('click')
    await vi.advanceTimersByTimeAsync(750)
    expect(document.body.querySelectorAll('[role="alert"]')).toHaveLength(1)
    const close = document.body.querySelector<HTMLButtonElement>('[aria-label="关闭消息提示"]')!
    close.click()
    await flushPromises()
    expect(document.body.querySelector('[role="alert"]')).toBeNull()
    expect(api.decideApproval).not.toHaveBeenCalled()
  })

  it("clears the flash when a valid reason is submitted and releases its timer on leaving", async () => {
    const wrapper = mount(ApprovalDetailView, {
      global: { stubs: { RouterLink: true, MoneyDisplay: true } },
    })
    await flushPromises()
    vi.useFakeTimers()
    const reject = wrapper.findAll('button').find(button => button.text() === '驳回')!
    await reject.trigger('click')
    expect(document.body.querySelector('[role="alert"]')).not.toBeNull()
    await wrapper.get('textarea').setValue('预算依据不足')
    expect(wrapper.get('textarea').attributes('aria-invalid')).toBe('false')
    await reject.trigger('click')
    await flushPromises()
    expect(api.decideApproval).toHaveBeenCalledWith('task-1', { action: 'REJECT', comment: '预算依据不足' }, expect.any(String))
    expect(document.body.querySelector('[role="alert"]')).toBeNull()
    await wrapper.get('textarea').setValue('不足')
    await wrapper.findAll('button').find(button => button.text() === '驳回')!.trigger('click')
    expect(document.body.querySelector('[role="alert"]')).not.toBeNull()
    wrapper.unmount()
    expect(vi.getTimerCount()).toBe(0)
  })

  it("submits an approval once with a UUID idempotency key", async () => {
    const wrapper = mount(ApprovalDetailView, {
      global: { stubs: { RouterLink: true, MoneyDisplay: true } },
    })
    await flushPromises()

    const approve = wrapper.findAll("button").find(button => button.text().includes("批准"))
    await approve?.trigger("click")
    await flushPromises()

    expect(api.decideApproval).toHaveBeenCalledTimes(1)
    expect(api.decideApproval).toHaveBeenCalledWith(
      "task-1",
      { action: "APPROVE", comment: null },
      expect.stringMatching(/^[0-9a-f-]{36}$/),
    )
  })

  it('clearly identifies a void review and locks it after the leader approves', async () => {
    const review = { ...detail, task: { ...detail.task, kind: 'VOID' as const }, procurement: { ...detail.procurement, status: 'VOID_PENDING' as const }, void_reason: '项目取消，无需继续采购' }
    vi.mocked(api.approvalTask).mockResolvedValueOnce(review).mockResolvedValue({ ...review, task: { ...review.task, status: 'APPROVED' as const } })
    vi.mocked(api.decideApproval).mockResolvedValue({ task_id: 'task-1', task_status: 'APPROVED', purchase_status: 'VOIDED', decision_id: 'decision-1', workflow_run_id: 'void-run', next_task_id: null, idempotent_replay: false })
    const wrapper = mount(ApprovalDetailView, { global: { stubs: { RouterLink: true, MoneyDisplay: true } } })
    await flushPromises()
    expect(wrapper.text()).toContain('作废申请审批')
    expect(wrapper.text()).toContain('项目取消，无需继续采购')
    await wrapper.findAll('button').find(button => button.text() === '同意作废')!.trigger('click'); await flushPromises()
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('批准作废'))
    expect(wrapper.text()).toContain('采购申请已标记为已作废')
    expect(wrapper.findAll('button').find(button => button.text() === '同意作废')!.attributes('disabled')).toBeDefined()
  })
})
