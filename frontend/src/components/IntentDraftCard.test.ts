import { flushPromises, mount, RouterLinkStub } from "@vue/test-utils"
import { describe, expect, it } from "vitest"

import type { ChatMessage, PurchaseStatus } from "../api/types"
import IntentDraftCard from "./IntentDraftCard.vue"

function message(status: ChatMessage["status"] = "COMPLETED"): ChatMessage {
  return {
    id: "message-1",
    session_id: "session-1",
    sender: "ASSISTANT",
    content: "请补充采购用途。",
    status,
    run_id: "run-1",
    created_at: "2026-10-21T08:00:00Z",
    payload_json: {
      intent: {
        category: "笔记本电脑",
        item_description: "笔记本电脑",
        quantity: 10,
        unit_price_limit: "6000.00",
        total_budget: "60000.00",
        purpose: null,
        priority: "NORMAL",
        notes: null,
      },
      missing_fields: ["purpose"],
      follow_up_question: "请补充采购用途。",
      requires_confirmation: true,
      source: "MOCK",
    },
  }
}

describe("IntentDraftCard", () => {
  it("requires missing fields before emitting confirmation", async () => {
    const wrapper = mount(IntentDraftCard, { props: { message: message() } })

    await wrapper.get("form").trigger("submit")
    expect(wrapper.emitted("confirm")).toBeUndefined()
    expect(wrapper.text()).toContain("请填写采购用途")

    await wrapper.findAll("textarea")[0].setValue("研发办公")
    await wrapper.get("form").trigger("submit")

    const emitted = wrapper.emitted("confirm")
    expect(emitted).toHaveLength(1)
    expect(emitted?.[0]?.[0]).toMatchObject({
      quantity: 10,
      unit_price_limit: "6000.00",
      purpose: "研发办公",
    })
  })

  it("does not infer draft status from intent confirmation when business state is unavailable", () => {
    const confirmed = message("CONFIRMED")
    if (confirmed.payload_json) {
      confirmed.payload_json.confirmed_intent = {
        ...confirmed.payload_json.intent!,
        purpose: "研发办公",
      }
      confirmed.payload_json.purchase_request_id = "procurement-1"
    }
    const wrapper = mount(IntentDraftCard, {
      props: { message: confirmed },
      global: { stubs: { RouterLink: RouterLinkStub } },
    })

    expect(wrapper.text()).toContain("已确认")
    expect(wrapper.text()).toContain("申请状态暂不可用")
    expect(wrapper.text()).not.toContain("尚未提交审批")
    expect(wrapper.text()).not.toContain("查看草稿")
    expect(wrapper.getComponent(RouterLinkStub).props("to")).toBe(
      "/procurements/procurement-1",
    )
    expect(wrapper.find("button[type='submit']").exists()).toBe(false)
  })

  it.each<[PurchaseStatus, string]>([
    ["DRAFT", "采购申请已生成，尚未提交审批"],
    ["SUBMITTED", "采购申请已提交"],
    ["PENDING_APPROVAL", "采购申请待审批"],
    ["APPROVED", "采购申请已批准"],
    ["REJECTED", "采购申请已驳回"],
    ["ORDERED", "采购申请已模拟下单"],
    ["RECEIVED", "采购申请已模拟收货"],
    ["CLOSED", "采购申请已关闭"],
    ["CANCELLED", "采购申请已撤销"],
  ])("shows current business status %s while the message stays CONFIRMED", (status, note) => {
    const confirmed = message("CONFIRMED")
    confirmed.payload_json!.purchase_request_id = "procurement-1"
    const wrapper = mount(IntentDraftCard, {
      props: { message: confirmed, procurement: { id: "procurement-1", status, version: 2, updated_at: "" } },
      global: { stubs: { RouterLink: RouterLinkStub } },
    })
    expect(wrapper.text()).toContain(note)
    expect(wrapper.text()).toContain("查看采购申请")
    if (status !== "DRAFT") expect(wrapper.text()).not.toContain("草稿")
    wrapper.unmount()
  })

  it("recalculates the read-only total when quantity or unit price changes", async () => {
    const wrapper = mount(IntentDraftCard, {
      props: { message: message() },
      global: { stubs: { RouterLink: RouterLinkStub } },
    })
    const moneyInputs = wrapper.findAll("input[type='number']")

    await moneyInputs[1].setValue("9000")

    expect(moneyInputs[2].attributes("readonly")).toBeDefined()
    expect((moneyInputs[2].element as HTMLInputElement).value).toBe("90000.00")

    await wrapper.findAll("textarea")[0].setValue("研发办公")
    await wrapper.get("form").trigger("submit")
    expect(wrapper.emitted("confirm")?.[0]?.[0]).toMatchObject({
      unit_price_limit: "9000.00",
      total_budget: "90000.00",
    })
  })

  it('explains missing fields before confirmation and focuses the missing purpose after a failed click', async () => {
    const wrapper = mount(IntentDraftCard, { props: { message: message() }, attachTo: document.body })
    expect(wrapper.get('.intent-card-header').text()).toContain('待补充信息')
    expect(wrapper.get('.intent-confirmation-help').text()).toContain('还需补充：采购用途')
    expect(wrapper.get('.intent-confirmation-help').text()).toContain('确认成功后，采购申请才会显示在“采购申请”列表中')
    expect(wrapper.text()).not.toContain('采购需求草稿')
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(wrapper.get('.intent-confirmation-help [role=alert]').text()).toContain('确认未完成，请先补充或修正：采购用途')
    expect(document.activeElement).toBe(wrapper.get('[data-intent-field=purpose]').element)
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await wrapper.get('[data-intent-field=purpose]').setValue('部门办公打印')
    expect(wrapper.get('.intent-card-header').text()).toContain('待确认')
    expect(wrapper.find('.intent-confirmation-help [role=alert]').exists()).toBe(false)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('confirm')?.[0]?.[0]).toMatchObject({ purpose: '部门办公打印' })
    wrapper.unmount()
  })

  it('does not accept whitespace purposes or invalid quantities and locks fields while confirming', async () => {
    const incomplete = message()
    incomplete.payload_json!.intent!.purpose = '   '
    incomplete.payload_json!.intent!.quantity = 1.5
    const wrapper = mount(IntentDraftCard, { props: { message: incomplete } })
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('.intent-confirmation-help').text()).toContain('采购数量')
    expect(wrapper.get('.intent-confirmation-help').text()).toContain('采购用途')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await wrapper.setProps({ busy: true })
    expect(wrapper.findAll('input, select, textarea').every(field => field.attributes('disabled') !== undefined)).toBe(true)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps server confirmation errors visible within the card instead of claiming success', () => {
    const wrapper = mount(IntentDraftCard, { props: { message: message(), confirmationError: '网络连接中断，请重试' } })
    expect(wrapper.get('.intent-confirmation-help [role=alert]').text()).toContain('网络连接中断')
    expect(wrapper.text()).not.toContain('需求已确认')
    expect(wrapper.find('button[type=submit]').exists()).toBe(true)
    wrapper.unmount()
  })
})
