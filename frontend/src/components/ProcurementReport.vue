<script setup lang="ts">
import { computed, ref } from "vue"
import { Download, FileCheck2 } from "@lucide/vue"
import { api } from "../api/client"
import { analysisAgents, analysisAgentLabels, quoteSourceLabels, type ProcurementReport } from "../api/types"
import MoneyDisplay from "./MoneyDisplay.vue"
import SupplierComparison from "./SupplierComparison.vue"
import ReportEvidenceList from "./ReportEvidenceList.vue"
import { listedQuotes } from "../reportSelection"

const props = defineProps<{
  report: ProcurementReport; submitted?: boolean; approvalTaskId?: string
  canConfirmQuote?: boolean; confirmingQuote?: boolean
}>()
const emit = defineEmits<{ confirmQuote: [supplierId: string, sourceId: string] }>()
const downloading = ref(false)
const error = ref("")
const quoteChoices = ref<Record<string, string>>({})
const priceReviews = computed(() => {
  const facts = props.report.facts
  const supplierIds = new Map(facts.supplier_review?.ranking.map(row => [row.name, row.id]))
  return [...(facts.knowledge_price_conflicts ?? []), ...(facts.confirmed_knowledge_prices ?? [])]
    .map(review => ({ ...review, supplier_id: review.supplier_id ?? supplierIds.get(review.supplier) }))
})
const hasConfirmedPrices = computed(() => props.report.facts.knowledge_quotes?.some(row => row.price_confirmation))
const online = computed(() => props.report.facts.research_mode === "ONLINE")
const knowledgeApproval = computed(() => props.report.facts.approval_basis === 'KNOWLEDGE')
const eligibleCount = computed(() => props.report.facts.candidates.filter(candidate => candidate.eligible).length)
const quotes = computed(() => listedQuotes(props.report))
const deliveryLimit = computed(() => props.report.facts.requirement.max_delivery_workdays)
const requirementFields = [
  ["title", "申请标题"],
  ["category", "采购品类"],
  ["item_description", "商品描述"],
  ["quantity", "采购数量"],
  ["unit_price_limit", "单价上限"],
  ["total_budget", "总预算"],
  ["max_delivery_workdays", "最晚交货（工作日）"],
  ["purpose", "采购用途"],
  ["priority", "优先级"],
  ["notes", "备注"],
] as const
const priorityLabels: Record<string, string> = { LOW: "低", NORMAL: "普通", HIGH: "高" }
const requirementRows = computed(() => requirementFields.flatMap(([key, label]) => {
  const raw = props.report.facts.requirement[key]
  if (raw == null || raw === "") return []
  const value = key === "priority" ? priorityLabels[raw] ?? "未知" : String(raw)
  const money = (key === "unit_price_limit" || key === "total_budget") && Number.isFinite(Number(raw))
  return [{ key, label, value, money }]
}))
const riskLabels = { LOW: "低", MEDIUM: "中", HIGH: "高", UNKNOWN: "待核验" }
const riskLabel = computed(() => riskLabels[props.report.risk_level] ?? "待核验")
const riskRows = computed(() => {
  const review = props.report.risk_review
  return review ? [
    { title: "综合风险评级", level: review.level, ...review.basis },
    ...review.items,
  ] : []
})
const webSources = computed(() => Object.entries(props.report.facts.sources).filter(([, value]) => value.url))
const priceLabels: Record<string, string> = { EXACT: "商品页标价", RANGE: "区间价下限", FROM: "起价", CONDITIONAL: "附条件价", INSTALLMENT: "分期金额" }
function supplierSummary(summary: string) {
  return props.report.facts.supplier_review
    ? summary.replace("暂无可识别供应商", "暂无正式入围供应商")
    : summary
}
function sourceHref(value?: string) {
  try { const url = new URL(value || ""); return ['http:', 'https:'].includes(url.protocol) && !url.username ? url.href : undefined }
  catch { return undefined }
}
async function download() {
  downloading.value = true
  error.value = ""
  try {
    const text = props.approvalTaskId
      ? await api.approvalReport(props.approvalTaskId)
      : await api.analysisReport(props.report.request_id, props.report.analysis_id)
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }))
    const link = document.createElement("a")
    link.href = url; link.download = `采购分析报告-v${props.report.report_version}.md`
    document.body.appendChild(link); link.click(); link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch { error.value = "报告下载失败，请检查访问权限后重试。" }
  finally { downloading.value = false }
}
</script>

<template>
  <section
    class="procurement-report"
    aria-label="采购分析报告"
  >
    <div class="panel-heading">
      <div>
        <h2><FileCheck2 :size="20" />采购分析报告 · 第 {{ report.report_version }} 版</h2>
        <p>{{ submitted ? '随申请提交的报告版本' : '请核对后随采购申请提交' }} · {{ new Date(report.generated_at).toLocaleString('zh-CN') }}</p>
      </div>
      <button
        class="secondary-button"
        type="button"
        :disabled="downloading"
        @click="download"
      >
        <Download :size="16" />{{ downloading ? '下载中' : '下载报告' }}
      </button>
    </div>
    <p class="report-provenance">
      {{ report.provider === 'OLLAMA' ? '本地 Ollama' : 'MOCK 演示' }} · {{ report.model }} · 综合风险：{{ riskLabel }}
      <a
        v-if="report.risk_review"
        href="#report-risk-basis"
      >查看评级依据</a>
    </p>
    <aside
      class="report-checks"
      aria-label="报告模式与提交条件"
    >
      <h3>{{ online ? '真实报价模式（ONLINE）' : '流程演练模式（OFFLINE_DEMO）' }}</h3>
      <p>{{ online ? '测试文档和 DEMO 报价不能作为真实采购依据。' : '历史 / 测试 DEMO 报价仅用于模拟流程，不代表真实市场报价。' }}</p>
      <p v-if="knowledgeApproval">
        按知识库原文报批 · {{ report.facts.approval_quote_count ?? 0 }} 家正式入围供应商符合条件 · {{ report.facts.blockers.length ? '存在阻断项，暂不可提交审批' : '请核对报告后提交审批' }}
      </p>
      <p v-else>
        已登记候选 {{ report.facts.candidates.length }} 个 · 符合提交条件 {{ eligibleCount }} 个 · {{ report.facts.blockers.length ? '存在阻断项，暂不可提交审批' : '无报价阻断项，请核对报告后提交审批' }}
      </p>
      <p v-if="!knowledgeApproval && online && !report.facts.candidates.length">
        知识库用于检索资料；上传文档不会自动创建库存和供应商报价。请由采购员登记核对后的报价，再重新生成报告。
      </p>
    </aside>
    <p
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p>
    <p class="report-summary">
      {{ supplierSummary(report.summary) }}
    </p>
    <div
      v-if="requirementRows.length"
      id="report-requirements"
      class="report-table-panel requirement-table-panel"
    >
      <table class="business-table requirement-table">
        <caption>采购需求</caption>
        <colgroup>
          <col class="requirement-label-column">
          <col>
        </colgroup>
        <thead>
          <tr>
            <th scope="col">项目</th>
            <th scope="col">内容</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in requirementRows"
            :key="row.key"
          >
            <th scope="row">{{ row.label }}</th>
            <td>
              <MoneyDisplay
                v-if="row.money"
                :value="row.value"
              />
              <template v-else>
                {{ row.value }}
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <section v-if="priceReviews.length" aria-label="知识库报价核对">
      <div v-for="review in priceReviews" :key="review.supplier_id || review.supplier" class="business-table-wrap">
        <table class="business-table">
          <caption>{{ review.supplier }} · {{ review.confirmation ? '报价已确认' : '报价冲突待核对' }}</caption>
          <thead>
            <tr>
              <th scope="col">原文单价</th>
              <th scope="col">报价出处</th>
              <th scope="col">核价状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="quote in review.quotes" :key="quote.source_id">
              <td><MoneyDisplay :value="quote.unit_price" /></td>
              <td><ReportEvidenceList :report="report" :ids="[quote.source_id]" /></td>
              <td v-if="review.confirmation?.source_id === quote.source_id">
                已采用 · {{ review.confirmation.confirmed_by }}
              </td>
              <td v-else-if="canConfirmQuote && review.supplier_id">
                <label>
                  <input
                    v-model="quoteChoices[review.supplier_id]"
                    type="radio"
                    :name="review.supplier_id"
                    :value="quote.source_id"
                    :aria-label="`选用 ${quote.unit_price} 元`"
                    :disabled="confirmingQuote"
                  > 选用此报价
                </label>
              </td>
              <td v-else>{{ review.confirmation ? '未采用' : '待采购员确认' }}</td>
            </tr>
          </tbody>
        </table>
        <button
          v-if="canConfirmQuote && review.supplier_id"
          type="button"
          class="secondary-button"
          :disabled="confirmingQuote || !quoteChoices[review.supplier_id]"
          @click="emit('confirmQuote', review.supplier_id, quoteChoices[review.supplier_id])"
        >确认报价并重新生成报告</button>
      </div>
    </section>
    <div
      v-if="report.facts.knowledge_quotes?.length"
      class="business-table-wrap"
    >
      <table
        class="business-table"
        aria-label="知识库报价比较"
      >
        <caption>知识库报价比较 · 按原文单价及本次采购数量计算</caption>
        <thead>
          <tr>
            <th>供应商</th><th>需求数量</th><th>原文可供</th><th>单价</th>
            <th>合计</th><th>预算余量</th><th>交期（工作日）</th><th>报价出处</th>
            <th v-if="hasConfirmedPrices">价格项 /30</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="quote in report.facts.knowledge_quotes"
            :key="quote.supplier"
          >
            <td><strong>{{ quote.supplier }}</strong><small>{{ quote.price_only ? '已核价 · 采购条件待核对' : quote.shortlisted ? '正式入围' : '备选' }}</small></td>
            <td>{{ quote.quantity }}</td><td>{{ quote.stock ?? '待核对' }}</td>
            <td><MoneyDisplay :value="quote.unit_price" /></td><td><MoneyDisplay :value="quote.total_price" /></td>
            <td><MoneyDisplay :value="quote.budget_difference" /></td>
            <td>{{ quote.delivery_workdays ?? '待核对' }}</td>
            <td>
              <ReportEvidenceList
                :report="report"
                :ids="[quote.source]"
              />
            </td>
            <td v-if="hasConfirmedPrices">{{ quote.price_score ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <SupplierComparison
      :key="report.analysis_id"
      :report="report"
    />
    <div
      v-if="report.facts.blockers.length"
      class="inline-error"
      role="alert"
    >
      <p
        v-for="issue in report.facts.blockers"
        :key="issue"
      >
        {{ issue }}
      </p>
    </div>
    <div
      v-if="!knowledgeApproval"
      class="business-table-wrap"
    >
      <table class="business-table">
        <caption>报价对比 · 金额由后端计算</caption>
        <thead>
          <tr>
            <th>候选商品 / 供应商</th><th>需求数量</th><th>可用库存</th><th>人民币单价</th><th>合计</th><th>预算差额</th><th v-if="deliveryLimit">
              交期（工作日）
            </th><th>来源</th><th>校验</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!quotes.length">
            <td :colspan="deliveryLimit ? 9 : 8">
              暂无可列出的关联报价
            </td>
          </tr>
          <tr
            v-for="candidate in quotes"
            :id="`report-quote-${candidate.id}`"
            :key="candidate.id"
          >
            <td><strong>{{ candidate.model }}</strong><small>{{ candidate.supplier }} · {{ candidate.id === report.recommended_candidate_id ? '模型推荐' : '候选' }}</small></td>
            <td>{{ candidate.quantity }}</td><td>{{ candidate.stock }}</td><td><MoneyDisplay :value="candidate.unit_price" /></td>
            <td><MoneyDisplay :value="candidate.total_price" /></td><td><MoneyDisplay :value="candidate.budget_difference" /></td>
            <td v-if="deliveryLimit">
              {{ candidate.delivery_workdays ?? '待核对' }}
            </td>
            <td>{{ quoteSourceLabels[candidate.source_type] }}</td>
            <td>{{ candidate.eligible ? (deliveryLimit ? '预算、库存及交期符合' : '库存及预算符合') : '不满足提交条件' }}<small v-if="candidate.ineligible_reason">{{ candidate.ineligible_reason }}</small></td>
          </tr>
        </tbody>
      </table>
    </div>
    <section
      v-if="report.facts.research_mode === 'ONLINE'"
      class="market-evidence"
    >
      <h3>公开网页市场标价</h3>
      <p>按抓取时点记录。商品配置、起价/促销条件和税运需核对；外币不会自动换算成人民币，网页标价也不等于正式供应商承诺。</p>
      <div
        v-if="report.facts.market_prices?.length"
        class="business-table-wrap"
      >
        <table class="business-table">
          <thead><tr><th>商品 / 配置</th><th>页面标价</th><th>价格类型</th><th>抓取时间与来源</th></tr></thead>
          <tbody>
            <tr
              v-for="offer in report.facts.market_prices"
              :key="offer.id"
            >
              <td><strong>{{ offer.product_name }}</strong><small>{{ offer.sku || offer.specification }}</small><small>{{ offer.seller }}</small></td>
              <td>{{ offer.currency }} {{ offer.unit_price }}<small v-if="offer.currency !== 'CNY'">外币，不与人民币预算直接比较</small></td>
              <td>{{ priceLabels[offer.price_kind] || '需核对条件' }}<small>配置与交易条件待核对</small></td>
              <td>
                <a
                  v-if="sourceHref(offer.source_url)"
                  :href="sourceHref(offer.source_url)"
                  target="_blank"
                  rel="noopener noreferrer"
                >查看原商品页面</a><small>{{ new Date(offer.observed_at).toLocaleString('zh-CN') }}</small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p
        v-else
        class="inline-error"
        role="status"
      >
        尚未获得可核实商品归属及币种的公开标价。搜索摘要和网页零散价格未当作报价，请补充具体商品 URL 或登记有凭证的真实报价。
      </p>
      <details v-if="webSources.length">
        <summary>联网资料来源（{{ webSources.length }}）</summary><ul>
          <li
            v-for="[id, source] in webSources"
            :key="id"
          >
            <a
              v-if="sourceHref(source.url)"
              :href="sourceHref(source.url)"
              target="_blank"
              rel="noopener noreferrer"
            >{{ source.reference || source.url }}</a><span v-else>{{ source.reference }}</span>
            · {{ source.kind === 'WEB_SEARCH_SNIPPET' ? '仅搜索摘要，未核实正文' : '已记录原页面或报价凭证，主体仍需核验' }}
            <small v-if="source.observed_at"> · {{ new Date(source.observed_at).toLocaleString('zh-CN') }}</small>
          </li>
        </ul>
      </details>
    </section>
    <div
      class="report-table-panel analysis-table-panel"
      role="region"
      aria-label="分析结论表"
      tabindex="0"
    >
      <table class="business-table analysis-table">
        <caption>五阶段分析结论</caption>
        <colgroup>
          <col class="stage-column">
          <col>
          <col class="risk-column">
          <col class="source-column">
        </colgroup>
        <thead>
          <tr>
            <th scope="col">分析阶段</th>
            <th scope="col">分析结论</th>
            <th scope="col">风险等级</th>
            <th scope="col">依据与引用</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="name in analysisAgents"
            :key="name"
          >
            <th scope="row">{{ analysisAgentLabels[name].replace(/ Agent$/, "") }}</th>
            <td>
              <p>{{ name === "supplier_agent" || name === "report_agent"
                ? supplierSummary(report.agents[name].summary)
                : report.agents[name].summary }}</p>
              <ul v-if="report.agents[name].findings.length || report.agents[name].concerns.length">
                <li
                  v-for="finding in report.agents[name].findings"
                  :key="finding"
                >
                  {{ finding }}
                </li>
                <li
                  v-for="concern in report.agents[name].concerns"
                  :key="concern"
                  class="report-concerns"
                >
                  待核对 · {{ concern }}
                </li>
              </ul>
            </td>
            <td>{{ riskLabels[report.agents[name].risk_level] ?? "待核验" }}</td>
            <td>
              <ReportEvidenceList
                v-if="report.agents[name].evidence_ids.length"
                :report="report"
                :ids="report.agents[name].evidence_ids"
              />
              <span v-else>暂无可引用依据</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div
      v-if="riskRows.length"
      id="report-risk-basis"
      class="report-table-panel analysis-table-panel"
      role="region"
      aria-label="风险评估表"
      tabindex="0"
    >
      <table class="business-table analysis-table">
        <caption>风险评估明细</caption>
        <colgroup>
          <col class="risk-item-column">
          <col class="risk-column">
          <col>
          <col class="source-column">
        </colgroup>
        <thead>
          <tr>
            <th scope="col">风险事项</th>
            <th scope="col">风险等级</th>
            <th scope="col">判定依据</th>
            <th scope="col">原文引用</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="(row, index) in riskRows"
            :key="index"
          >
            <th scope="row">{{ row.title }}</th>
            <td>{{ riskLabels[row.level] ?? "待核验" }}</td>
            <td>{{ row.detail }}</td>
            <td>
              <ReportEvidenceList
                v-if="row.evidence_ids.length"
                :report="report"
                :ids="row.evidence_ids"
              />
              <span v-else>暂无可引用依据</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <aside
      v-if="!report.risk_review"
      class="report-checks"
    >
      <h3>提交前待核对事项</h3><ul>
        <li
          v-for="warning in report.facts.warnings"
          :key="warning"
        >
          {{ warning }}
        </li>
      </ul>
    </aside>
  </section>
</template>

<style scoped>
.report-table-panel {
  margin: 1rem 0 1.25rem;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  overflow-x: auto;
  scroll-margin-top: 5rem;
}

.report-table-panel table {
  table-layout: fixed;
}

.report-table-panel caption {
  padding: 0.85rem 0.9rem;
  color: var(--text-primary);
  font-size: 0.95rem;
  font-weight: 650;
}

.report-table-panel :is(th, td) {
  height: auto;
  padding: 0.55rem 0.9rem;
  font: inherit;
  line-height: 1.5;
  overflow-wrap: anywhere;
  vertical-align: top;
}

.report-table-panel thead {
  background: var(--bg-muted);
}

.requirement-label-column {
  width: 12rem;
}

.report-table-panel tbody th {
  color: var(--text-secondary);
  font-weight: 600;
}

.requirement-table tbody td {
  white-space: pre-wrap;
}

.report-table-panel tbody tr:last-child > * {
  border-bottom: 0;
}

.requirement-table {
  min-width: 0;
}

.analysis-table {
  min-width: 44rem;
}

.analysis-table tbody th {
  white-space: normal;
}

.stage-column {
  width: 7rem;
}

.risk-item-column {
  width: 10rem;
}

.risk-column {
  width: 5.5rem;
}

.source-column {
  width: 28%;
}

.analysis-table :is(p, ul) {
  margin: 0;
}

.analysis-table ul {
  padding-inline-start: 1rem;
}

.analysis-table p + ul,
.analysis-table li + li {
  margin-top: 0.3rem;
}

@media (max-width: 640px) {
  .requirement-label-column {
    width: 8rem;
  }
}
</style>
