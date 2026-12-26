<script setup lang="ts">
import { displayRole } from "../ui/labels"
import { displayStatus } from "../ui/labels"
import { AlertCircle, ArrowLeft, Check, ShieldAlert, X } from "@lucide/vue"
import { computed, onBeforeUnmount, onMounted, ref } from "vue"
import { useRoute } from "vue-router"

import { api, ApiError } from "../api/client"
import { createIdempotencyKey } from "../api/idempotency"
import type { ApprovalTaskDetail } from "../api/types"
import { quoteSourceLabels } from "../api/types"
import MoneyDisplay from "../components/MoneyDisplay.vue"
import ProcurementReportView from "../components/ProcurementReport.vue"

const route = useRoute()
const detail = ref<ApprovalTaskDetail | null>(null)
const loading = ref(true)
const deciding = ref(false)
const error = ref("")
const success = ref("")
const rejectReason = ref("")
const pendingKey = ref("")
const pendingSignature = ref("")
const validationMessage = ref("")
const validationSequence = ref(0)
const reasonInput = ref<HTMLTextAreaElement | null>(null)
const reasonChecked = ref(false)
let validationTimer: ReturnType<typeof setTimeout> | undefined

function dismissValidation() {
  clearTimeout(validationTimer)
  validationMessage.value = ""
}
function showReasonValidation() {
  dismissValidation()
  reasonChecked.value = true
  validationSequence.value++
  validationMessage.value = "驳回理由至少需要 5 个字符。"
  reasonInput.value?.focus()
  validationTimer = setTimeout(dismissValidation, 1000)
}
onBeforeUnmount(dismissValidation)

const taskId = computed(() => String(route.params.taskId || ""))
const canDecide = computed(() => detail.value?.task.status === "PENDING" && !detail.value.historical)
const isVoid = computed(() => detail.value?.task.kind === 'VOID')

async function load(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    detail.value = await api.approvalTask(taskId.value)
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "无法读取审批详情"
  } finally {
    loading.value = false
  }
}

async function decide(action: "APPROVE" | "REJECT"): Promise<void> {
  if (!detail.value || !canDecide.value || deciding.value) return
  const comment = action === "REJECT" ? rejectReason.value.trim() : null
  if (action === "REJECT" && (comment?.length || 0) < 5) {
    showReasonValidation()
    return
  }
  dismissValidation()
  const label = action === "APPROVE" ? (isVoid.value ? '批准作废' : "批准") : (isVoid.value ? '拒绝作废' : "驳回")
  if (!window.confirm(`确认${label}“${detail.value.procurement.title}”？此操作会推进审批工作流。`)) return
  const signature = JSON.stringify({ action, comment })
  deciding.value = true
  error.value = ""
  success.value = ""
  try {
    if (pendingSignature.value !== signature) {
      pendingKey.value = createIdempotencyKey()
      pendingSignature.value = signature
    }
    const result = await api.decideApproval(taskId.value, { action, comment }, pendingKey.value)
    success.value = isVoid.value ? (result.purchase_status === 'VOIDED' ? '作废申请已批准，采购申请已标记为已作废。' : '作废申请已驳回，采购申请恢复已批准状态。') : result.purchase_status === "PENDING_APPROVAL"
      ? "本级审批已完成，工作流已恢复并等待下一级审批。"
      : `审批已完成，采购申请状态为 ${result.purchase_status}。`
    pendingKey.value = ""
    pendingSignature.value = ""
    await load()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "审批操作失败"
  } finally {
    deciding.value = false
  }
}

onMounted(load)
</script>

<template>
  <Teleport to="body">
    <Transition name="approval-flash">
      <div
        v-if="validationMessage"
        :key="validationSequence"
        class="approval-validation-flash"
        role="alert"
        aria-atomic="true"
      >
        <AlertCircle
          :size="19"
          aria-hidden="true"
        />
        <span>{{ validationMessage }}</span>
        <button
          type="button"
          aria-label="关闭消息提示"
          @click="dismissValidation"
        >
          <X
            :size="16"
            aria-hidden="true"
          />
        </button>
      </div>
    </Transition>
  </Teleport>
  <div class="business-page approval-detail-page">
    <RouterLink
      class="back-link"
      to="/approvals"
    >
      <ArrowLeft :size="16" />返回审批列表
    </RouterLink>
    <div
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </div>
    <div
      v-if="success"
      class="inline-success"
      role="status"
    >
      {{ success }}
    </div>
    <div
      v-if="loading"
      class="business-state"
    >
      正在加载审批详情...
    </div>
    <template v-else-if="detail">
      <header class="business-header">
        <div>
          <p class="overline">
            APPROVAL TASK · STAGE {{ detail.task.stage }}
          </p>
          <h1>{{ detail.procurement.title }}</h1>
          <p
            v-if="isVoid"
            class="approval-void-label"
          >
            作废审批 · {{ detail.void_reason }}
          </p>
          <p>{{ detail.procurement.requester.username }} · {{ detail.procurement.category }} · {{ detail.procurement.purpose }}</p>
        </div>
        <span :class="['status-badge', detail.task.status.toLowerCase()]">{{ displayStatus(detail.task.status) }}</span>
      </header>
      <p
        v-if="detail.historical"
        class="report-provenance"
      >
        这是历史审批任务，以下展示当次提交的内容与报告，不能用于审批当前版本。
      </p>

      <section class="procurement-summary-band">
        <div><span>数量</span><strong>{{ detail.procurement.quantity }}</strong></div>
        <div><span>单价上限</span><strong><MoneyDisplay :value="detail.procurement.unit_price_limit" /></strong></div>
        <div><span>总预算</span><strong><MoneyDisplay :value="detail.procurement.total_budget" /></strong></div>
        <div><span>采购状态</span><strong>{{ displayStatus(detail.procurement.status) }}</strong></div>
      </section>

      <ProcurementReportView
        v-if="detail.procurement.submitted_report"
        :report="detail.procurement.submitted_report"
        :approval-task-id="detail.task.id"
        submitted
      />
      <p
        v-else
        class="report-provenance"
      >
        此历史申请提交时未附分析报告。
      </p>
      <div class="approval-layout">
        <section class="approval-main">
          <div
            v-if="detail.procurement.submitted_report?.facts.approval_basis !== 'KNOWLEDGE'"
            class="panel-heading"
          >
            <div>
              <p class="overline">
                CANDIDATE QUOTATIONS
              </p><h2>候选采购方案</h2>
            </div><span>{{ detail.procurement.candidates.length }} 项</span>
          </div>
          <div
            v-if="detail.procurement.submitted_report?.facts.approval_basis !== 'KNOWLEDGE'"
            class="approval-candidate-list"
          >
            <div
              v-for="candidate in detail.procurement.candidates"
              :key="candidate.id"
            >
              <span><strong>{{ candidate.model }}</strong><small>{{ candidate.sku }} · {{ candidate.supplier_name }} · {{ quoteSourceLabels[candidate.source_type] }}</small></span>
              <span>{{ candidate.quantity }} × <MoneyDisplay :value="candidate.unit_price" /></span>
              <strong><MoneyDisplay :value="candidate.total_price" /></strong>
            </div>
          </div>

          <div class="panel-heading approval-chain-heading">
            <div>
              <p class="overline">
                SEQUENTIAL REVIEW
              </p><h2>审批进度</h2>
            </div>
          </div>
          <ol class="approval-chain">
            <li
              v-for="item in detail.approval_chain"
              :key="item.id"
              :class="item.status.toLowerCase()"
            >
              <span class="stage-index">{{ item.stage }}</span>
              <span><strong>{{ item.assignee.username }}</strong><small>{{ displayRole(item.approver_role) }}</small></span>
              <span :class="['status-badge', item.status.toLowerCase()]">{{ displayStatus(item.status) }}</span>
              <p v-if="item.decision_comment">
                {{ item.decision_comment }}
              </p>
            </li>
          </ol>
        </section>

        <aside class="decision-panel">
          <ShieldAlert :size="22" />
          <p class="overline">
            HUMAN DECISION
          </p>
          <h2>{{ isVoid ? '作废申请审批' : `第 ${detail.task.stage} 级审批` }}</h2>
          <p>{{ isVoid ? '同意后采购申请将标记为已作废；拒绝后恢复已批准状态。请核对作废理由后处理。' : '批准后申请将继续流转；驳回后结束本次审批。请核对申请内容并填写处理意见。' }}</p>
          <p v-if="isVoid">
            <strong>作废理由：</strong>{{ detail.void_reason }}
          </p>
          <label><span>驳回理由（5–500 字）</span><textarea
            ref="reasonInput"
            v-model="rejectReason"
            rows="5"
            maxlength="500"
            :aria-invalid="reasonChecked && rejectReason.trim().length < 5"
            :disabled="!canDecide || deciding"
          /></label>
          <div class="decision-actions">
            <button
              class="danger-button"
              type="button"
              :disabled="!canDecide || deciding"
              @click="decide('REJECT')"
            >
              <X :size="17" />{{ isVoid ? '拒绝作废' : '驳回' }}
            </button>
            <button
              class="primary-button"
              type="button"
              :disabled="!canDecide || deciding"
              @click="decide('APPROVE')"
            >
              <Check :size="17" />{{ deciding ? "处理中" : isVoid ? '同意作废' : "批准" }}
            </button>
          </div>
          <small v-if="!canDecide">该任务已处理，审批按钮已锁定。</small>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
.approval-validation-flash { position: fixed; top: max(1.5rem, env(safe-area-inset-top)); left: 50%; z-index: 200; display: flex; align-items: center; gap: .625rem; width: max-content; max-width: calc(100vw - 2rem); padding: .875rem 1rem; border: 1px solid #f0cdca; border-radius: .75rem; background: #fff5f4; color: var(--danger, #bb3028); box-shadow: 0 .5rem 2rem rgb(45 29 26 / 14%); font-size: .875rem; line-height: 1.6; transform: translateX(-50%); }
.approval-validation-flash > svg { flex-shrink: 0; }
.approval-validation-flash > button { display: grid; place-items: center; flex: 0 0 1.75rem; width: 1.75rem; height: 1.75rem; padding: 0; border: 0; border-radius: .375rem; background: transparent; color: inherit; cursor: pointer; }
.approval-validation-flash > button:hover { background: rgb(187 48 40 / 8%); }
.approval-validation-flash > button:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.approval-flash-enter-active, .approval-flash-leave-active { transition: opacity .16s ease, transform .16s ease; }
.approval-flash-enter-from, .approval-flash-leave-to { opacity: 0; transform: translate(-50%, -.5rem); }
@media (prefers-reduced-motion: reduce) { .approval-flash-enter-active, .approval-flash-leave-active { transition: none; } }
</style>
