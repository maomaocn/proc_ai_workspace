<script setup lang="ts">
import { Check, FileCheck2 } from "@lucide/vue"
import { computed, nextTick, reactive, ref, watch } from "vue"

import type { ChatMessage, ChatProcurement, PurchaseIntent, PurchaseStatus } from "../api/types"

const props = defineProps<{
  message: ChatMessage
  busy?: boolean
  confirmationError?: string
  procurement?: ChatProcurement
  procurementState?: "loading" | "ready" | "error"
}>()
const emit = defineEmits<{
  confirm: [intent: PurchaseIntent]
}>()

const submitted = ref(false)
const form = ref<HTMLFormElement | null>(null)

function sourceIntent(): PurchaseIntent {
  const payload = props.message.payload_json
  const intent = payload?.confirmed_intent || payload?.intent || {
    category: null,
    item_description: null,
    quantity: null,
    unit_price_limit: null,
    total_budget: null,
    purpose: null,
    priority: "NORMAL",
    notes: null,
  }
  return { ...intent, max_delivery_workdays: intent.max_delivery_workdays ?? null }
}

const draft = reactive<PurchaseIntent>(sourceIntent())
watch(() => props.message, () => Object.assign(draft, sourceIntent()))

function syncTotalBudget(): void {
  const quantity = Number(draft.quantity)
  const unitPrice = Number(draft.unit_price_limit)
  draft.total_budget = quantity > 0 && unitPrice > 0
    ? (quantity * unitPrice).toFixed(2)
    : null
}

watch([() => draft.quantity, () => draft.unit_price_limit], syncTotalBudget)

const problems = computed(() => {
  const rows: { field: string; label: string }[] = []
  if (!draft.category?.trim()) rows.push({ field: 'category', label: '采购品类' })
  const quantity = Number(draft.quantity)
  if (!Number.isInteger(quantity) || quantity < 1 || quantity > 100000) rows.push({ field: 'quantity', label: '采购数量（1–100000的整数）' })
  const price = Number(draft.unit_price_limit)
  if (!Number.isFinite(price) || price <= 0) rows.push({ field: 'unit_price_limit', label: '单价预算上限（大于0）' })
  if (draft.max_delivery_workdays != null && String(draft.max_delivery_workdays) !== '') {
    const days = Number(draft.max_delivery_workdays)
    if (!Number.isInteger(days) || days < 1 || days > 3650) rows.push({ field: 'max_delivery_workdays', label: '交期上限（1–3650的整数）' })
  }
  if (!draft.purpose?.trim()) rows.push({ field: 'purpose', label: '采购用途' })
  return rows
})
const requiredComplete = computed(() => problems.value.length === 0)
const problemLabels = computed(() => problems.value.map(row => row.label).join('、'))
const isConfirmed = computed(() => props.message.status === "CONFIRMED")
const currentStatus = computed(() => props.procurement?.id === props.message.payload_json?.purchase_request_id
  ? props.procurement?.status : undefined)
const statusNotes: Record<PurchaseStatus, string> = {
  DRAFT: "采购申请已生成，尚未提交审批；请核对分析报告后提交。",
  SUBMITTED: "采购申请已提交。",
  PENDING_APPROVAL: "采购申请待审批，请查看当前审批环节。",
  APPROVED: "采购申请已批准。",
  REJECTED: "采购申请已驳回。",
  ORDERED: "采购申请已模拟下单。",
  RECEIVED: "采购申请已模拟收货。",
  CLOSED: "采购申请已关闭。",
  CANCELLED: "采购申请已撤销。",
  VOID_PENDING: "作废申请待上级审批，采购执行已暂停。",
  VOIDED: "采购申请已作废，如需采购请新建申请。",
}
const confirmationNote = computed(() => currentStatus.value
  ? statusNotes[currentStatus.value]
  : props.procurementState === "loading"
    ? "采购需求已确认，正在读取申请状态…"
    : "采购需求已确认，申请状态暂不可用，请查看申请。")

async function focusMissing(): Promise<void> {
  const first = problems.value[0]
  if (!first) return
  await nextTick()
  const field = form.value?.querySelector<HTMLElement>(`[data-intent-field="${first.field}"]`)
  field?.focus({ preventScroll: true })
  field?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
}
function invalid(field: string) { return submitted.value && problems.value.some(row => row.field === field) }
function submit(): void {
  if (props.busy || isConfirmed.value) return
  submitted.value = true
  if (!requiredComplete.value) { void focusMissing(); return }
  syncTotalBudget()
  emit("confirm", {
    ...draft,
    unit_price_limit: Number(draft.unit_price_limit).toFixed(2),
    max_delivery_workdays: draft.max_delivery_workdays || null,
  })
}
</script>

<template>
  <section
    class="intent-card"
    aria-label="结构化采购意图"
  >
    <header class="intent-card-header">
      <div>
        <p class="overline">
          STRUCTURED INTENT
        </p>
        <h3>{{ isConfirmed ? "已确认的采购需求" : "待确认的采购需求" }}</h3>
      </div>
      <span :class="['status-badge', isConfirmed ? 'success' : 'pending']">
        <Check
          v-if="isConfirmed"
          :size="14"
        />
        {{ isConfirmed ? "需求已确认" : busy ? "正在确认" : submitted && !requiredComplete ? "确认未完成" : !requiredComplete ? "待补充信息" : "待确认" }}
      </span>
    </header>

    <div
      v-if="!isConfirmed"
      class="intent-confirmation-help"
      :class="{ 'has-error': Boolean(confirmationError) || (submitted && !requiredComplete) }"
      :aria-busy="busy"
    >
      <p
        v-if="confirmationError"
        role="alert"
      >
        确认未完成：{{ confirmationError }}。可重试，系统会避免重复创建申请。
      </p>
      <p
        v-else-if="submitted && !requiredComplete"
        role="alert"
      >
        确认未完成，请先补充或修正：{{ problemLabels }}。
      </p>
      <p
        v-else-if="busy"
        role="status"
      >
        正在保存确认结果，请稍候…
      </p>
      <p v-else-if="!requiredComplete">
        还需补充：{{ problemLabels }}。
      </p>
      <p v-else>
        信息已齐全，请确认需求并创建采购申请。
      </p>
      <small>确认成功后，采购申请才会显示在“采购申请”列表中。</small>
      <button
        v-if="!requiredComplete"
        type="button"
        class="intent-complete-fields"
        :disabled="busy"
        @click="focusMissing"
      >
        填写{{ problems[0]?.label }}
      </button>
    </div>

    <form
      ref="form"
      class="intent-form"
      novalidate
      @submit.prevent="submit"
    >
      <label>
        <span>采购品类 *</span>
        <input
          v-model.trim="draft.category"
          data-intent-field="category"
          maxlength="100"
          required
          :aria-invalid="invalid('category') || undefined"
          :disabled="isConfirmed || busy"
          placeholder="例如：笔记本电脑"
        >
        <small
          v-if="submitted && !draft.category"
          class="field-error"
        >请填写采购品类</small>
      </label>
      <label>
        <span>商品描述</span>
        <input
          v-model.trim="draft.item_description"
          :disabled="isConfirmed || busy"
          maxlength="500"
          placeholder="型号或配置偏好"
        >
      </label>
      <label>
        <span>数量 *</span>
        <input
          v-model.number="draft.quantity"
          data-intent-field="quantity"
          required
          max="100000"
          :aria-invalid="invalid('quantity') || undefined"
          :disabled="isConfirmed || busy"
          min="1"
          type="number"
        >
        <small
          v-if="invalid('quantity')"
          class="field-error"
        >数量须为1–100000的整数</small>
      </label>
      <label>
        <span>单价上限（元）*</span>
        <input
          v-model="draft.unit_price_limit"
          data-intent-field="unit_price_limit"
          required
          :aria-invalid="invalid('unit_price_limit') || undefined"
          :disabled="isConfirmed || busy"
          min="0.01"
          step="0.01"
          type="number"
        >
        <small
          v-if="invalid('unit_price_limit')"
          class="field-error"
        >请填写大于0的单价预算</small>
      </label>
      <label>
        <span>总预算（元）</span>
        <input
          v-model="draft.total_budget"
          :disabled="isConfirmed || busy"
          aria-readonly="true"
          min="0.01"
          readonly
          step="0.01"
          type="number"
        >
      </label>
      <label>
        <span>优先级</span>
        <select
          v-model="draft.priority"
          :disabled="isConfirmed || busy"
        >
          <option value="LOW">低</option>
          <option value="NORMAL">普通</option>
          <option value="HIGH">高</option>
        </select>
      </label>
      <label>
        <span>最晚交货（工作日）</span>
        <input
          v-model.number="draft.max_delivery_workdays"
          data-intent-field="max_delivery_workdays"
          type="number"
          min="1"
          max="3650"
          :aria-invalid="invalid('max_delivery_workdays') || undefined"
          :disabled="isConfirmed || busy"
          placeholder="选填"
        >
      </label>
      <label class="wide-field">
        <span>采购用途 *</span>
        <textarea
          v-model.trim="draft.purpose"
          data-intent-field="purpose"
          maxlength="500"
          required
          :aria-invalid="invalid('purpose') || undefined"
          :disabled="isConfirmed || busy"
          rows="2"
          placeholder="说明使用部门和业务用途"
        />
        <small
          v-if="submitted && !draft.purpose"
          class="field-error"
        >请填写采购用途</small>
      </label>
      <label class="wide-field">
        <span>备注</span>
        <textarea
          v-model.trim="draft.notes"
          maxlength="1000"
          :disabled="isConfirmed || busy"
          rows="2"
          placeholder="其他约束或偏好"
        />
      </label>

      <div class="intent-actions wide-field">
        <p
          v-if="isConfirmed"
          class="confirmation-note"
          :class="{ negative: currentStatus === 'REJECTED' || currentStatus === 'CANCELLED', muted: !currentStatus }"
          role="status"
        >
          <FileCheck2 :size="17" />
          {{ confirmationNote }}
          <RouterLink
            v-if="message.payload_json?.purchase_request_id"
            :to="`/procurements/${message.payload_json.purchase_request_id}`"
          >
            查看采购申请
          </RouterLink>
        </p>
        <button
          v-else
          class="primary-button"
          type="submit"
          :disabled="busy"
        >
          <Check :size="17" />
          {{ busy ? "正在确认" : "确认需求并创建申请" }}
        </button>
      </div>
    </form>
  </section>
</template>
