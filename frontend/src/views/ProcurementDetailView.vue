<script setup lang="ts">
import { displayRole, displayStatus } from "../ui/labels"
import {
  ArrowLeft,
  CheckCircle2,
  GitBranch,
  PackageCheck,
  RefreshCw,
  Save,
  Send,
  Sparkles,
  Truck,
  XCircle,
} from "@lucide/vue"
import { computed, nextTick, onMounted, reactive, ref } from "vue"
import { useRoute, useRouter } from "vue-router"

import { api, ApiError } from "../api/client"
import { createIdempotencyKey } from "../api/idempotency"
import type {
  ApprovalPreview,
  FulfillmentStatus,
  Procurement,
  ProcurementAnalysis,
  PurchaseStatus,
} from "../api/types"
import { analysisAgentLabels, quoteSourceLabels, type AnalysisAgent } from "../api/types"
import { auth } from "../auth/store"
import MoneyDisplay from "../components/MoneyDisplay.vue"
import AnalysisStages from "../components/AnalysisStages.vue"
import AnalysisActivity from "../components/AnalysisActivity.vue"
import ProcurementReportView from "../components/ProcurementReport.vue"
import { useAnalysisProgress } from "../composables/useAnalysisProgress"
import RequestErrorDialog from '../components/RequestErrorDialog.vue'
import ProcurementActionDialog from '../components/ProcurementActionDialog.vue'
import { canDeletePurchase, type ProcurementAction, type ProcurementActionRequest } from '../ui/procurementActions'

const route = useRoute()
const router = useRouter()
const lifecycleRequest = ref<ProcurementActionRequest | null>(null)
const isOwner = computed(() => request.value?.requester_id === auth.user.value?.id)
async function lifecycleComplete(action: ProcurementAction) {
  lifecycleRequest.value = null
  submitKey.value = ''
  cancelKey.value = ''
  if (action === 'delete') { await router.push('/procurements'); return }
  analysis.value = null
  await load()
  success.value = action === 'reopen' ? '已转回草稿，请编辑后重新分析并提交审批。' : action === 'void' ? '作废申请已提交上级审批，采购执行已暂停。' : '采购申请已撤销。'
}
const request = ref<Procurement | null>(null)
const analysis = ref<ProcurementAnalysis | null>(null)
const loading = ref(true)
const saving = ref(false)
const planning = ref(false)
const submitting = ref(false)
const cancelling = ref(false)
const fulfilling = ref(false)
const fulfillmentDialogOpen = ref(false)
const fulfillmentKey = ref("")
const fulfillmentNote = ref("")
const submitDialogOpen = ref(false)
const reportReviewed = ref(false)
const marketQuery = ref("")
const marketUrls = ref("")
const supplierNames = ref("")
const approvalPreview = ref<ApprovalPreview | null>(null)
const submitKey = ref("")
const cancelKey = ref("")
const error = ref("")
const errorBanner = ref<HTMLElement | null>(null)
const actionFailure = ref<{ title: string; message: string; requestId?: string } | null>(null)
const success = ref("")
const form = reactive({
  title: "",
  category: "",
  item_description: "",
  quantity: 1,
  unit_price_limit: "",
  max_delivery_workdays: "",
  purpose: "",
  priority: "NORMAL" as "LOW" | "NORMAL" | "HIGH",
  notes: "",
})

function showActionFailure(title: string, caught: unknown, fallback: string) {
  error.value = caught instanceof ApiError ? caught.message : fallback
  actionFailure.value = {
    title, message: error.value,
    requestId: caught instanceof ApiError ? caught.requestId : undefined,
  }
}
async function closeActionFailure() {
  actionFailure.value = null
  await nextTick()
  errorBanner.value?.focus()
  errorBanner.value?.scrollIntoView?.({ block: 'nearest' })
}

const requestId = computed(() => String(route.params.requestId || ""))
const analysisBusy = computed(() => analysis.value && ['PENDING', 'RUNNING'].includes(analysis.value.status))
const confirmingQuote = ref(false)
const visibleReport = computed(() => request.value?.submitted_report || analysis.value?.report)
const knowledgeApproval = computed(() => visibleReport.value?.facts.approval_basis === 'KNOWLEDGE')
const formDirty = computed(() => request.value && Object.entries(form).some(([key, value]) =>
  String(value) !== String((request.value as unknown as Record<string, unknown>)[key] ?? ""),
))
const analysisProgress = useAnalysisProgress(requestId, analysis, () => { void load() })
const canEdit = computed(() => request.value?.status === "DRAFT"
  && request.value.requester_id === auth.user.value?.id && !analysisBusy.value)
const canConfirmQuote = computed(() => request.value?.status === "DRAFT"
  && auth.user.value?.roles.includes("PROCUREMENT") && !formDirty.value
  && analysis.value?.status === "READY" && analysis.value.source_version === request.value.version)
const canSubmit = computed(() => {
  const current = analysis.value
  const facts = current?.report?.facts
  if (!canEdit.value || formDirty.value || current?.status !== 'READY'
      || current.source_version !== request.value?.version || !facts || facts.blockers.length) return false
  return facts.approval_basis === 'KNOWLEDGE'
    ? (facts.approval_quote_count ?? 0) > 0
    : Boolean(request.value?.candidates?.some(
      candidate => candidate.stock_sufficient && candidate.within_unit_limit && candidate.within_total_budget,
    ))
})
const fulfillmentStatuses: PurchaseStatus[] = ["APPROVED", "ORDERED", "RECEIVED", "CLOSED"]
const fulfillmentSteps: FulfillmentStatus[] = ["ORDERED", "RECEIVED", "CLOSED"]
const nextFulfillmentStatus = computed<FulfillmentStatus | null>(() => {
  const current = request.value?.status
  if (current === "APPROVED") return "ORDERED"
  if (current === "ORDERED") return "RECEIVED"
  if (current === "RECEIVED") return "CLOSED"
  return null
})
const canFulfill = computed(() => Boolean(
  nextFulfillmentStatus.value && auth.user.value?.roles.includes("PROCUREMENT"),
))
const showFulfillment = computed(() => request.value
  ? fulfillmentStatuses.includes(request.value.status)
  : false)
const fulfillmentLabels: Record<FulfillmentStatus, string> = {
  ORDERED: "确认模拟下单",
  RECEIVED: "确认模拟收货",
  CLOSED: "关闭采购单",
}

function fulfillmentStepState(step: FulfillmentStatus): "done" | "current" | "pending" {
  const currentIndex = fulfillmentStatuses.indexOf(request.value?.status || "APPROVED")
  const stepIndex = fulfillmentStatuses.indexOf(step)
  if (stepIndex <= currentIndex) return "done"
  if (stepIndex === currentIndex + 1) return "current"
  return "pending"
}

function fillForm(item: Procurement): void {
  form.title = item.title
  form.category = item.category
  form.item_description = item.item_description
  form.quantity = item.quantity
  form.unit_price_limit = item.unit_price_limit
  form.max_delivery_workdays = String(item.max_delivery_workdays ?? "")
  form.purpose = item.purpose
  form.priority = item.priority
  form.notes = item.notes || ""
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    request.value = await api.procurement(requestId.value)
    fillForm(request.value)
    if (request.value.status === 'DRAFT' && (
      request.value.requester_id === auth.user.value?.id || auth.user.value?.roles.includes("PROCUREMENT")
    )) {
      analysis.value = await api.latestAnalysis(requestId.value)
    }
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "无法读取采购申请"
  } finally {
    loading.value = false
  }
}

async function save(): Promise<void> {
  if (!request.value || !canEdit.value || saving.value) return
  saving.value = true
  error.value = ""
  success.value = ""
  try {
    request.value = await api.updateProcurement(request.value.id, {
      version: request.value.version,
      ...form,
      notes: form.notes.trim() || null,
      max_delivery_workdays: form.max_delivery_workdays ? Number(form.max_delivery_workdays) : null,
    })
    analysis.value = null
    fillForm(request.value)
    success.value = "采购草稿已保存，旧候选方案已清除。"
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "采购草稿保存失败"
  } finally {
    saving.value = false
  }
}

async function buildPlan(): Promise<void> {
  if (!request.value || !canEdit.value || formDirty.value || planning.value) return
  planning.value = true
  error.value = ""
  success.value = ""
  try {
    const options = { market_query: marketQuery.value.trim() || undefined,
      market_urls: marketUrls.value.split(/\n/).map(v => v.trim()).filter(Boolean),
      supplier_names: supplierNames.value.split(/\n/).map(v => v.trim()).filter(Boolean) }
    analysis.value = await api.startAnalysis(request.value.id, request.value.version, options)
    success.value = "五阶段分析已加入后台队列，报告完成后请核对再提交。"
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "采购分析启动失败"
  } finally {
    planning.value = false
  }
}

async function confirmQuote(supplierId: string, sourceId: string): Promise<void> {
  const draft = request.value
  const current = analysis.value
  if (!draft || !current || !canConfirmQuote.value || confirmingQuote.value) return
  confirmingQuote.value = true
  error.value = ""
  success.value = ""
  try {
    const updated = await api.confirmKnowledgeQuote(draft.id, current.id, draft.version, supplierId, sourceId)
    if (requestId.value !== draft.id) return
    analysis.value = updated
    success.value = "报价已确认，采购报告已加入后台分析队列。"
  } catch (caught) {
    if (requestId.value === draft.id) showActionFailure("报价确认失败", caught, "请重新打开报告后再确认报价。")
  } finally {
    confirmingQuote.value = false
  }
}

async function openSubmitDialog(): Promise<void> {
  if (!request.value || !canSubmit.value) return
  error.value = ""
  try {
    approvalPreview.value = await api.approvalPreview(request.value.id)
    reportReviewed.value = false
    submitDialogOpen.value = true
  } catch (caught) {
    showActionFailure('无法预览审批流程', caught, '无法预览审批链，请稍后重试')
  }
}

async function submitForApproval(): Promise<void> {
  if (!request.value || !canSubmit.value || !reportReviewed.value || submitting.value) return
  submitting.value = true
  error.value = ""
  success.value = ""
  try {
    submitKey.value ||= createIdempotencyKey()
    await api.submitProcurement(request.value.id, request.value.version, submitKey.value, analysis.value?.id)
    submitDialogOpen.value = false
    submitKey.value = ""
    success.value = "采购申请已提交，审批工作流正在等待第一级人工决策。"
    await load()
  } catch (caught) {
    submitDialogOpen.value = false
    showActionFailure('提交审批失败', caught, '采购申请提交失败，请检查网络及申请状态后重试')
  } finally {
    submitting.value = false
  }
}

async function cancelDraft(): Promise<void> {
  if (!request.value || !canEdit.value || cancelling.value) return
  if (!window.confirm(`确认取消草稿“${request.value.title}”？后续可转回草稿编辑并重新报批。`)) return
  cancelling.value = true
  error.value = ""
  success.value = ""
  try {
    cancelKey.value ||= createIdempotencyKey()
    await api.cancelProcurement(request.value.id, request.value.version, cancelKey.value)
    cancelKey.value = ""
    success.value = "采购草稿已取消。"
    await load()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "采购草稿取消失败"
  } finally {
    cancelling.value = false
  }
}

function openFulfillmentDialog(): void {
  if (!canFulfill.value) return
  fulfillmentNote.value = ""
  fulfillmentDialogOpen.value = true
}

async function advanceFulfillment(): Promise<void> {
  if (!request.value || !nextFulfillmentStatus.value || !canFulfill.value || fulfilling.value) return
  fulfilling.value = true
  error.value = ""
  success.value = ""
  const target = nextFulfillmentStatus.value
  try {
    fulfillmentKey.value ||= createIdempotencyKey()
    await api.transitionFulfillment(
      request.value.id,
      target,
      request.value.version,
      fulfillmentNote.value.trim() || null,
      fulfillmentKey.value,
    )
    fulfillmentKey.value = ""
    fulfillmentDialogOpen.value = false
    success.value = `模拟履约状态已更新为 ${target}。`
    await load()
  } catch (caught) {
    fulfillmentDialogOpen.value = false
    showActionFailure('履约操作失败', caught, '采购履约状态更新失败，请检查申请状态后重试')
  } finally {
    fulfilling.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="business-page">
    <RouterLink
      class="back-link"
      to="/procurements"
    >
      <ArrowLeft :size="16" />
      返回采购列表
    </RouterLink>
    <div
      v-if="error"
      ref="errorBanner"
      class="inline-error"
      role="alert"
      tabindex="-1"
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
      正在加载采购详情...
    </div>
    <template v-else-if="request">
      <header class="business-header procurement-detail-header">
        <div>
          <p class="overline">
            PURCHASE REQUEST · {{ request.id.slice(0, 8).toUpperCase() }}
          </p>
          <h1>{{ request.title }}</h1>
          <p>{{ request.requester.username }} · 版本 {{ request.version }} · {{ request.status === "DRAFT" ? "尚未提交审批" : displayStatus(request.status) }}</p>
        </div>
        <div class="header-actions">
          <template v-if="isOwner">
            <button
              v-if="request.status === 'PENDING_APPROVAL'"
              class="secondary-button"
              type="button"
              @click="lifecycleRequest = { action: 'withdraw', items: [request] }"
            >
              撤销申请
            </button>
            <button
              v-if="['REJECTED', 'CANCELLED'].includes(request.status)"
              class="primary-button"
              type="button"
              @click="lifecycleRequest = { action: 'reopen', items: [request] }"
            >
              编辑并重新报批
            </button>
            <button
              v-if="request.status === 'APPROVED'"
              class="secondary-button"
              type="button"
              @click="lifecycleRequest = { action: 'void', items: [request] }"
            >
              申请作废
            </button>
            <button
              v-if="canDeletePurchase(request, auth.user.value?.id)"
              class="danger-text-button"
              type="button"
              @click="lifecycleRequest = { action: 'delete', items: [request] }"
            >
              删除申请
            </button>
          </template>
          <span :class="['status-badge', request.status.toLowerCase()]">{{ request.status === "DRAFT" ? "草稿" : displayStatus(request.status) }}</span>
          <button
            v-if="canEdit"
            class="danger-text-button"
            type="button"
            :disabled="cancelling"
            @click="cancelDraft"
          >
            <XCircle :size="16" />{{ cancelling ? "取消中" : "取消草稿" }}
          </button>
          <button
            v-if="canEdit"
            class="primary-button"
            type="button"
            :disabled="!canSubmit || submitting"
            @click="openSubmitDialog"
          >
            <Send :size="16" />提交审批
          </button>
        </div>
      </header>
      <p
        v-if="request.status === 'VOID_PENDING'"
        class="inline-error"
        role="status"
      >
        作废申请正在等待上级审批，采购执行已暂停。作废理由：{{ request.void_reason }}
      </p>
      <p
        v-if="request.status === 'VOIDED'"
        class="inline-success"
        role="status"
      >
        本申请已获上级批准作废。如仍需采购，请新建申请并重新报批。
      </p>

      <p
        v-if="request.copy_count"
        class="inline-success"
      >
        已完成全部审批，已向采购部 {{ request.copy_count }} 位接收人发送站内抄送。
      </p>
      <section class="procurement-summary-band">
        <div><span>数量</span><strong>{{ request.quantity }}</strong></div>
        <div><span>单价上限</span><strong><MoneyDisplay :value="request.unit_price_limit" /></strong></div>
        <div><span>服务端总预算</span><strong><MoneyDisplay :value="request.total_budget" /></strong></div>
        <div v-if="knowledgeApproval">
          <span>正式入围</span><strong>{{ visibleReport?.facts.supplier_review?.shortlisted_count ?? 0 }}</strong>
        </div>
        <div v-else>
          <span>候选方案</span><strong>{{ request.candidates?.length || 0 }}</strong>
        </div>
      </section>

      <p
        v-if="analysisProgress.error.value"
        class="inline-error"
        role="alert"
      >
        {{ analysisProgress.error.value }}
      </p>
      <AnalysisStages
        v-if="analysis"
        :analysis="analysis"
        :live="analysisProgress.transport.value === 'live'"
      >
        <template
          v-if="canEdit"
          #failure-action
        >
          <small v-if="formDirty">请先保存需求变更，再重新生成报告。</small>
          <button
            v-else
            class="secondary-button"
            type="button"
            :disabled="planning"
            @click="buildPlan"
          >
            {{ planning ? '正在启动分析' : '重新生成报告' }}
          </button>
        </template>
      </AnalysisStages>
      <ProcurementReportView
        v-if="visibleReport"
        :key="visibleReport.analysis_id"
        :report="visibleReport"
        :submitted="Boolean(request.submitted_report)"
        :can-confirm-quote="canConfirmQuote"
        :confirming-quote="confirmingQuote"
        @confirm-quote="confirmQuote"
      />
      <p
        v-if="request.status === 'DRAFT' && analysis && analysis.source_version !== request.version"
        class="inline-error"
        role="status"
      >
        当前报告对应旧需求版本，请重新生成报告。
      </p>

      <section
        v-if="showFulfillment"
        class="fulfillment-band"
      >
        <div class="fulfillment-copy">
          <p class="overline">
            DEMO FULFILLMENT
          </p>
          <h2>采购履约</h2>
          <p>本地模拟状态，不会连接供应商、付款系统或真实 ERP。</p>
        </div>
        <ol
          class="fulfillment-track"
          aria-label="采购履约进度"
        >
          <li class="done">
            <CheckCircle2 :size="18" />
            <span><strong>已批准</strong><small>APPROVED</small></span>
          </li>
          <li
            v-for="step in fulfillmentSteps"
            :key="step"
            :class="fulfillmentStepState(step)"
          >
            <CheckCircle2
              v-if="fulfillmentStepState(step) === 'done'"
              :size="18"
            />
            <span
              v-else
              class="track-marker"
            />
            <span><strong>{{ step === 'ORDERED' ? '已下单' : step === 'RECEIVED' ? '已收货' : '已关闭' }}</strong><small>{{ step }}</small></span>
          </li>
        </ol>
        <div class="fulfillment-action">
          <button
            v-if="canFulfill && nextFulfillmentStatus"
            class="primary-button"
            type="button"
            :disabled="fulfilling"
            @click="openFulfillmentDialog"
          >
            <Truck
              v-if="nextFulfillmentStatus === 'ORDERED'"
              :size="17"
            />
            <PackageCheck
              v-else
              :size="17"
            />
            {{ fulfillmentLabels[nextFulfillmentStatus] }}
          </button>
          <small v-else-if="request.status === 'CLOSED'">履约流程已完成。</small>
          <small v-else>等待采购人员推进下一状态。</small>
        </div>
      </section>

      <div class="procurement-detail-grid">
        <section class="procurement-editor">
          <div class="panel-heading">
            <div>
              <p class="overline">
                REQUIREMENTS
              </p><h2>采购需求</h2>
            </div>
            <button
              v-if="canEdit"
              class="secondary-button"
              type="button"
              :disabled="saving"
              @click="save"
            >
              <Save :size="16" /> {{ saving ? "保存中" : "保存修改" }}
            </button>
          </div>
          <form
            class="business-form detail-form"
            @submit.prevent="save"
          >
            <label><span>标题</span><input
              v-model.trim="form.title"
              :disabled="!canEdit"
            ></label>
            <label><span>品类</span><input
              v-model.trim="form.category"
              :disabled="!canEdit"
            ></label>
            <label class="wide-field"><span>商品描述</span><input
              v-model.trim="form.item_description"
              :disabled="!canEdit"
            ></label>
            <label><span>数量</span><input
              v-model.number="form.quantity"
              type="number"
              min="1"
              :disabled="!canEdit"
            ></label>
            <label><span>单价上限（元）</span><input
              v-model="form.unit_price_limit"
              type="number"
              min="0.01"
              step="0.01"
              :disabled="!canEdit"
            ></label>
            <label><span>最晚交货（工作日）</span><input
              v-model="form.max_delivery_workdays"
              type="number"
              min="1"
              max="3650"
              placeholder="选填"
              :disabled="!canEdit"
            ></label>
            <label><span>优先级</span><select
              v-model="form.priority"
              :disabled="!canEdit"
            ><option value="LOW">低</option><option value="NORMAL">普通</option><option value="HIGH">高</option></select></label>
            <label class="wide-field"><span>用途</span><textarea
              v-model.trim="form.purpose"
              rows="3"
              :disabled="!canEdit"
            /></label>
            <label class="wide-field"><span>备注</span><textarea
              v-model="form.notes"
              rows="3"
              :disabled="!canEdit"
            /></label>
          </form>
        </section>

        <aside class="plan-control-panel">
          <p class="overline">
            PROCUREMENT ANALYSIS
          </p>
          <h2>分析与报告</h2>
          <p>联网搜索供应商公开资料与商品市场标价，结合已核对报价和获授权制度，由本地模型完成分析。</p>
          <label class="research-option"><span>公开检索的商品型号（可选）</span><input
            v-model="marketQuery"
            maxlength="200"
            :disabled="!canEdit"
            placeholder="品牌、型号、配置；不要填写内部用途或预算"
          ></label>
          <label class="research-option"><span>商品原网页（最多3个，每行一个）</span><textarea
            v-model="marketUrls"
            rows="3"
            :disabled="!canEdit"
            placeholder="https://厂商或经销商商品页面"
          /></label>
          <label class="research-option"><span>供应商全称（最多3家，每行一家）</span><textarea
            v-model="supplierNames"
            rows="3"
            :disabled="!canEdit"
            placeholder="工商登记全称，避免同名主体混淆"
          /></label>
          <small>仅公开检索这些商品/企业名称，不发送采购用途、备注或内部预算。无法核实的资料会保留待核验。</small>
          <button
            class="primary-button"
            type="button"
            :disabled="!canEdit || planning || Boolean(formDirty)"
            @click="buildPlan"
          >
            <RefreshCw
              v-if="planning || analysisBusy"
              :size="17"
              class="spinning"
            />
            <Sparkles
              v-else
              :size="17"
            />
            {{ planning ? "正在启动分析" : analysisBusy ? `${(analysisAgentLabels[analysis?.current_agent as AnalysisAgent] || '排队等待').replace(' Agent', '')}中` : "生成采购分析报告" }}
          </button>
          <small v-if="formDirty">请先保存需求变更，再生成报告或提交审批。</small>
          <AnalysisActivity
            v-else-if="analysisBusy && analysis"
            :analysis="analysis"
            :live="analysisProgress.transport.value === 'live'"
          />
          <small v-else-if="canEdit && !canSubmit">请核对与当前需求一致的完整报告及报批条件。</small>
          <small v-else-if="!canEdit">只有申请人可为草稿生成报告。</small>
        </aside>
      </div>

      <section
        v-if="!knowledgeApproval"
        class="candidate-section"
      >
        <div class="panel-heading">
          <div>
            <p class="overline">
              CANDIDATE QUOTATIONS
            </p><h2>候选商品与报价</h2>
          </div><span>{{ request.candidates?.length || 0 }} 项</span>
        </div>
        <div
          v-if="!request.candidates?.length"
          class="business-state compact"
        >
          尚未生成候选方案。
        </div>
        <div
          v-else
          class="candidate-grid"
        >
          <article
            v-for="candidate in request.candidates"
            :key="candidate.id"
            class="candidate-card"
          >
            <header><div><small>{{ candidate.item.sku }}</small><h3>{{ candidate.item.model }}</h3></div><span class="demo-badge">{{ quoteSourceLabels[candidate.source_quote.source_type] }}</span></header>
            <dl>
              <div><dt>供应商</dt><dd>{{ candidate.supplier.name }}</dd></div>
              <div><dt>库存</dt><dd>{{ candidate.item.available_qty }} / 需 {{ candidate.quantity }}</dd></div>
              <div><dt>报价单价</dt><dd><MoneyDisplay :value="candidate.unit_price" /></dd></div>
              <div><dt>方案总价</dt><dd><MoneyDisplay :value="candidate.total_price" /></dd></div>
            </dl>
            <div class="candidate-checks">
              <span :class="candidate.stock_sufficient ? 'ok' : 'risk'">{{ candidate.stock_sufficient ? "库存充足" : "库存不足" }}</span>
              <span :class="candidate.within_unit_limit && candidate.within_total_budget ? 'ok' : 'risk'">{{ candidate.within_unit_limit && candidate.within_total_budget ? "预算内" : "超出预算" }}</span>
            </div>
          </article>
        </div>
      </section>

      <section
        v-if="request.approval_tasks?.length"
        class="workflow-section"
      >
        <div class="panel-heading">
          <div>
            <p class="overline">
              LANGGRAPH WORKFLOW
            </p><h2>{{ request.approval_tasks?.[0]?.kind === 'VOID' ? '作废审批进度' : '审批进度' }}</h2>
          </div>
          <span>{{ displayStatus(request.workflow_run?.status || request.status) }}</span>
        </div>
        <ol class="approval-chain horizontal-chain">
          <li
            v-for="task in request.approval_tasks"
            :key="task.id"
            :class="task.status.toLowerCase()"
          >
            <span class="stage-index">{{ task.stage }}</span>
            <span><strong>{{ task.assignee.username }}</strong><small>{{ displayRole(task.approver_role) }}</small></span>
            <span :class="['status-badge', task.status.toLowerCase()]">{{ displayStatus(task.status) }}</span>
            <p v-if="task.decision_comment">
              {{ task.decision_comment }}
            </p>
          </li>
        </ol>
        <p
          v-if="request.workflow_run"
          class="workflow-meta"
        >
          <GitBranch :size="15" />运行 {{ request.workflow_run.id.slice(0, 8).toUpperCase() }} · Thread {{ request.workflow_run.graph_thread_id }}
        </p>
      </section>

      <section
        v-if="request.previous_approval_tasks?.length"
        class="workflow-section"
      >
        <div class="panel-heading">
          <div>
            <p class="overline">
              APPROVAL HISTORY
            </p><h2>历史审批记录</h2>
          </div>
        </div>
        <ol class="approval-chain">
          <li
            v-for="task in request.previous_approval_tasks"
            :key="task.id"
            :class="task.status.toLowerCase()"
          >
            <span class="stage-index">{{ task.stage }}</span><span><strong>{{ task.assignee.username }}</strong><small>{{ task.kind === 'VOID' ? '作废审批' : '采购审批' }} · {{ new Date(task.created_at).toLocaleString('zh-CN', { hour12: false }) }}</small></span><span :class="['status-badge', task.status.toLowerCase()]">{{ displayStatus(task.status) }}</span><p v-if="task.decision_comment">
              {{ task.decision_comment }}
            </p>
          </li>
        </ol>
      </section>
      <section
        v-if="request.audit_events?.length"
        class="audit-section"
      >
        <div class="panel-heading">
          <div>
            <p class="overline">
              IMMUTABLE TRACE
            </p><h2>审计记录</h2>
          </div><span>{{ request.audit_events.length }} 条</span>
        </div>
        <ol class="audit-timeline">
          <li
            v-for="event in request.audit_events"
            :key="event.id"
          >
            <span class="audit-dot" />
            <div><strong>{{ event.action }}</strong><small>{{ new Date(event.created_at).toLocaleString("zh-CN", { hour12: false }) }} · Request {{ event.request_id.slice(0, 8).toUpperCase() }}</small></div>
          </li>
        </ol>
      </section>
    </template>

    <Teleport to="body">
      <div
        v-if="fulfillmentDialogOpen && nextFulfillmentStatus"
        class="dialog-backdrop"
        role="presentation"
        @click.self="!fulfilling && (fulfillmentDialogOpen = false)"
      >
        <section
          class="submit-dialog"
          role="dialog"
          aria-modal="true"
          aria-labelledby="fulfillment-dialog-title"
        >
          <p class="overline">
            DEMO FULFILLMENT
          </p>
          <h2 id="fulfillment-dialog-title">
            {{ fulfillmentLabels[nextFulfillmentStatus] }}
          </h2>
          <p>此操作只更新本地演示状态并写入审计记录，不会执行真实下单、收货或付款。</p>
          <label class="dialog-note">
            <span>履约备注（可选）</span>
            <textarea
              v-model="fulfillmentNote"
              rows="3"
              maxlength="500"
            />
          </label>
          <div class="dialog-actions">
            <button
              class="secondary-button"
              type="button"
              :disabled="fulfilling"
              @click="fulfillmentDialogOpen = false"
            >
              返回检查
            </button>
            <button
              class="primary-button"
              type="button"
              :disabled="fulfilling"
              @click="advanceFulfillment"
            >
              <PackageCheck :size="16" />{{ fulfilling ? "处理中" : "确认模拟操作" }}
            </button>
          </div>
        </section>
      </div>
    </Teleport>

    <Teleport to="body">
      <div
        v-if="submitDialogOpen && approvalPreview"
        class="dialog-backdrop"
        role="presentation"
        @click.self="!submitting && (submitDialogOpen = false)"
      >
        <section
          class="submit-dialog"
          role="dialog"
          aria-modal="true"
          aria-labelledby="submit-dialog-title"
        >
          <p class="overline">
            APPROVAL PREVIEW
          </p>
          <h2 id="submit-dialog-title">
            确认提交审批
          </h2>
          <p>总预算 <strong><MoneyDisplay :value="approvalPreview.total_budget" /></strong>，提交后锁定{{ knowledgeApproval ? '采购需求、正式入围名单及原文证据' : '草稿内容和候选方案' }}。</p>
          <label class="report-review-confirmation">
            <input
              v-model="reportReviewed"
              type="checkbox"
            >
            我已核对第 {{ analysis?.report_version }} 版分析报告及待核验事项，将此报告随申请提交。
          </label>
          <ol class="preview-chain">
            <li
              v-for="stage in approvalPreview.stages"
              :key="stage.stage"
            >
              <span class="stage-index">{{ stage.stage }}</span>
              <span><strong>{{ stage.assignee_username }}</strong><small>{{ stage.assignee_department }} · {{ displayRole(stage.approver_role) }}</small></span>
            </li>
          </ol>
          <div class="dialog-actions">
            <button
              class="secondary-button"
              type="button"
              :disabled="submitting"
              @click="submitDialogOpen = false"
            >
              返回检查
            </button>
            <button
              class="primary-button"
              type="button"
              :disabled="submitting || !reportReviewed"
              @click="submitForApproval"
            >
              <Send :size="16" />{{ submitting ? "提交中" : "确认提交" }}
            </button>
          </div>
        </section>
      </div>
    </Teleport>
    <RequestErrorDialog
      :failure="actionFailure"
      @close="closeActionFailure"
    />
    <ProcurementActionDialog
      :request="lifecycleRequest"
      @close="lifecycleRequest = null"
      @complete="lifecycleComplete"
    />
  </div>
</template>
