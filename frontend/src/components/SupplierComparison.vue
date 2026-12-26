<script setup lang="ts">
import { computed } from "vue"
import type { ProcurementReport } from "../api/types"
import { supplierLists } from "../reportSelection"

const props = defineProps<{ report: ProcurementReport }>()
const sourceFields = [
  { key: 'price', label: '人民币单价', unit: '元' },
  { key: 'stock', label: '可供数量', unit: '件' },
  { key: 'delivery', label: '交期', unit: '个工作日' },
  { key: 'warranty', label: '保修', unit: '年' },
]
type SupplierRow = NonNullable<ProcurementReport['facts']['supplier_review']>['ranking'][number]
function fieldCheck(row: SupplierRow, key: string) {
  const original = row.document_facts?.[key]
  const checked = row.facts?.[key]
  return {
    original,
    source: original && props.report.facts.sources[original.source_id],
    quote: checked?.source_id.startsWith('quote:') ? checked : undefined,
  }
}
const review = computed(() => props.report.facts.supplier_review)
const deliveryLimit = computed(() => props.report.facts.requirement.max_delivery_workdays)
const lists = computed(() => supplierLists(props.report))
const groups = computed(() => [
  { label: "正式入围比较", rows: lists.value.formal },
  { label: "备选供应商", rows: lists.value.alternates },
])
const listed = computed(() => groups.value.flatMap(group => group.rows))
</script>

<template>
  <section
    v-if="review"
    class="supplier-comparison"
    aria-label="供应商筛选与评分"
  >
    <h3>供应商筛选与比较</h3>
    <p>已扫描所选知识库 {{ review.document_count }} 份文档、{{ review.chunk_count }} 个片段，识别 {{ review.supplier_count }} 家供应商，正式入围 {{ lists.formal.length }} 家，备选 {{ lists.alternates.length }} 家。</p>
    <p v-if="deliveryLimit">
      本次要求 {{ deliveryLimit }} 个工作日内交货。正式入围仅比较能核实在期限内交货的供应商。
    </p>
    <p v-if="review.note">
      {{ review.note }}
    </p>
    <p v-if="lists.formal.length < review.target_count">
      距离三家正式入围还差 {{ review.target_count - lists.formal.length }} 家。
    </p>
    <details><summary>评分标准 · 满分100分</summary><p>{{ review.rules }}</p></details>
    <template
      v-for="group in groups"
      :key="group.label"
    >
      <div
        v-if="group.rows.length"
        class="business-table-wrap"
      >
        <h4>{{ group.label }}</h4>
        <table class="business-table">
          <caption>统一评分 · 缺失项待核实并计0分 · 知识库记载需核对有效期与规格</caption>
          <thead>
            <tr>
              <th>排名 / 公司</th><th>价格 /30</th><th>供货 /25</th><th>交期 /20</th><th>保修 /15</th><th>凭证 /10</th><th>综合 /100</th><th v-if="deliveryLimit">
                交期（工作日）
              </th><th>条件状态</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="supplier in group.rows"
              :key="supplier.id"
            >
              <td><strong>{{ supplier.rank }}. {{ supplier.name }}</strong></td>
              <td
                v-for="criterion in supplier.criteria"
                :key="criterion.key"
              >
                {{ criterion.score ?? '待核实（计0）' }}
              </td>
              <td><strong>{{ supplier.total_score }}</strong></td>
              <td v-if="deliveryLimit">
                {{ supplier.facts?.delivery?.value }}
              </td>
              <td>{{ supplier.comparison_status }}<small v-if="report.facts.approval_basis === 'KNOWLEDGE'">{{ supplier.shortlisted ? '按知识库原文报批' : '备选供应商' }}</small><small v-else>{{ !supplier.shortlisted ? '备选，转为正式入围后方可提交' : supplier.executable ? '本环境存在可提交报价' : '本次报价、规格及凭证需核对' }}</small></td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
    <details
      v-if="listed.length"
    >
      <summary>查看入围和备选供应商的依据</summary>
      <article
        v-for="supplier in listed"
        :key="supplier.id"
        class="report-agent-section"
      >
        <details :open="supplier.shortlisted">
          <summary>{{ supplier.rank }}. {{ supplier.name }} · {{ supplier.total_score }}分 · {{ supplier.shortlisted ? '正式入围' : '备选' }}</summary>
          <p>{{ supplier.selection_reason }}</p>
          <dl
            v-if="supplier.document_facts"
            class="supplier-field-evidence"
            aria-label="逐项核对知识库原文"
          >
            <div
              v-for="field in sourceFields.map(field => ({ ...field, ...fieldCheck(supplier, field.key) }))"
              :key="field.key"
            >
              <dt>{{ field.label }}</dt>
              <dd>
                原文 {{ field.original ? `${field.original.value} ${field.unit}` : '待核对' }}
                <template v-if="field.source?.document_id">
                  · <RouterLink :to="{ name: 'knowledge-document', params: { documentId: field.source.document_id }, query: { chunk: field.source.chunk_id } }">
                    查看原文
                  </RouterLink>
                </template>
                <small v-if="field.original?.excerpt">{{ field.original.excerpt }}</small>
                <small v-if="field.quote">登记报价 {{ field.quote.value }} {{ field.unit }}</small>
              </dd>
            </div>
          </dl>
          <ul>
            <li
              v-for="reason in supplier.reasons"
              :key="reason"
            >
              {{ reason }}
            </li>
          </ul>
          <p>资料出处</p>
          <ul>
            <li
              v-for="sourceId in supplier.evidence_ids"
              :key="sourceId"
            >
              <RouterLink
                v-if="report.facts.sources[sourceId]?.document_id"
                :to="{ name: 'knowledge-document', params: { documentId: report.facts.sources[sourceId].document_id }, query: { chunk: report.facts.sources[sourceId].chunk_id } }"
              >
                {{ report.facts.sources[sourceId].filename }}{{ report.facts.sources[sourceId].page_number ? ` · 第${report.facts.sources[sourceId].page_number}页` : '' }}
              </RouterLink><span v-else>{{ report.facts.sources[sourceId]?.filename || report.facts.sources[sourceId]?.reference || sourceId }}</span>
              <template v-if="report.facts.sources[sourceId]?.document_id">
                · <RouterLink :to="{ name: 'knowledge-document', params: { documentId: report.facts.sources[sourceId].document_id }, query: { supplier: supplier.name, supplierChunk: report.facts.sources[sourceId].chunk_id } }">
                  查看档案状态
                </RouterLink>
              </template>
            </li>
          </ul>
        </details>
      </article>
    </details>
    <p
      v-for="warning in review.warnings"
      :key="warning"
      class="inline-error"
    >
      {{ warning }}
    </p>
  </section>
</template>
