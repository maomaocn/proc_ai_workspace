<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { api, ApiError } from '../api/client'
import type { SupplierExtraction } from '../api/types'
import { auth } from '../auth/store'

const props = defineProps<{ documentId: string; collectionId: string; canManageAccess: boolean; supplier?: string; supplierChunk?: string }>()
const panel = ref<HTMLElement | null>(null)
const job = ref<SupplierExtraction | null>(null)
const supplierFilter = ref('')
const reviewers = ref<{id: string; username: string; granted: boolean}[]>([])
const reviewerId = ref('')
const error = ref(''), busy = ref(false)
const reviewer = computed(() => reviewers.value.find(row => row.id === reviewerId.value))
const canReview = computed(() => auth.user.value?.permissions ? auth.user.value.permissions.includes('supplier:manage') : auth.user.value?.roles.some(role => ['PROCUREMENT','ADMIN'].includes(role)))
const labels = { PENDING: '等待后台提取', RUNNING: '正在提取供应商信息', READY: '提取完成', FAILED: '提取失败，可重试', STALE: '来源已更新，请使用最新档案' }
const draftLabels = { PENDING: '待采购员核对', CONFIRMED: '已确认关联', REJECTED: '未采纳', STALE: '来源已变化' }
function normalizeSupplier(value?: string | null) {
  return value?.normalize('NFKC').replace(/\s+/g, '').toLowerCase() || ''
}
const draftNames = computed(() => (job.value?.drafts || []).map(draft => ({
  draft, names: [normalizeSupplier(draft.proposed.name), normalizeSupplier(draft.supplier_name)],
})))
const referencedName = computed(() => normalizeSupplier(props.supplier))
const referencedDraft = computed(() => {
  const name = referencedName.value
  if (!name) return
  const exact = draftNames.value.filter(row => row.names.includes(name))
  const matches = exact.length ? exact : draftNames.value.filter(row => row.names.some(value => value.includes(name)))
  if (matches.length === 1) return matches[0]?.draft
  const chunk = props.supplierChunk
  if (chunk) {
    const cited = matches.filter(row => row.draft.evidence.some(source => source.chunk_id === chunk))
    if (cited.length === 1) return cited[0]?.draft
  }
})
const filteredDrafts = computed(() => {
  const query = normalizeSupplier(supplierFilter.value)
  if (query === referencedName.value && referencedDraft.value) return [referencedDraft.value]
  return draftNames.value.filter(row => row.names.some(value => value.includes(query))).map(row => row.draft)
})
let timer: ReturnType<typeof setTimeout> | undefined
let generation = 0
async function load() {
  const current = ++generation
  clearTimeout(timer)
  try {
    const result = await api.supplierExtraction(props.documentId)
    if (current !== generation) return
    job.value = result; error.value = ''
    if (!result || ['PENDING','RUNNING'].includes(result.status)) timer = setTimeout(() => { void load() }, 3000)
  } catch (caught) { if (current === generation) { job.value = null; error.value = caught instanceof ApiError ? caught.message : '提取状态读取失败，可刷新重试。' } }
}
async function retry() {
  if (busy.value) return
  busy.value = true
  try { await api.requestSupplierExtraction(props.documentId); await load() }
  catch (caught) { error.value = caught instanceof ApiError ? caught.message : '提取请求失败' }
  finally { busy.value = false }
}
async function loadReviewers() {
  if (!props.canManageAccess) { reviewers.value = []; return }
  try { reviewers.value = await api.supplierReviewers(props.collectionId); reviewerId.value = reviewers.value[0]?.id || '' }
  catch { reviewers.value = [] }
}
async function access() {
  if (!reviewer.value || busy.value) return
  const selected = reviewer.value
  if (!selected.granted && !window.confirm(`授权 ${selected.username} 查看本知识库中的全部资料并核对供应商？`)) return
  busy.value = true
  try {
    if (selected.granted) await api.revokeSupplierReviewer(props.collectionId, selected.id)
    else await api.grantSupplierReviewer(props.collectionId, selected.id)
    await loadReviewers()
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '授权更新失败' }
  finally { busy.value = false }
}
watch(() => [props.documentId, props.collectionId], () => { job.value = null; void load(); void loadReviewers() }, { immediate: true })
watch([() => props.supplier, () => props.supplierChunk], ([supplier]) => {
  supplierFilter.value = supplier || ''
}, { immediate: true })
watch([() => props.supplier, () => props.supplierChunk, () => job.value?.status, () => referencedDraft.value?.id], () => {
  if (!referencedName.value || normalizeSupplier(supplierFilter.value) !== referencedName.value) return
  const row = panel.value?.querySelector<HTMLElement>('[data-referenced-supplier]')
  if (row) {
    row.focus({ preventScroll: true })
    row.scrollIntoView?.({ block: 'center' })
  } else if (job.value?.status === 'READY') {
    panel.value?.scrollIntoView?.({ block: 'start' })
  }
}, { flush: 'post' })
onUnmounted(() => { generation++; clearTimeout(timer) })
</script>

<template>
  <section
    id="supplier-dossier-status"
    ref="panel"
    class="report-checks supplier-extraction-panel"
    aria-labelledby="supplier-dossier-title"
  >
    <div class="panel-heading">
      <h2 id="supplier-dossier-title">
        供应商档案状态
      </h2>
      <button
        type="button"
        class="secondary-button"
        @click="load"
      >
        刷新
      </button>
    </div>
    <p>
      {{ job ? labels[job.status] : '资料解析完成后，系统会自动提取供应商信息。' }}
      <template v-if="job?.status === 'READY'">
        · {{ job.drafts.length }} 份档案
      </template>
    </p>
    <p>采购报告可直接引用知识库档案。采购员可在此核对主体和登记报价。</p>
    <p
      v-if="error"
      class="inline-error"
      role="status"
    >
      {{ error }}
    </p>
    <button
      v-if="!job || job.status === 'FAILED'"
      class="secondary-button"
      type="button"
      :disabled="busy"
      @click="retry"
    >
      {{ busy ? '处理中' : '提取 / 重试' }}
    </button>
    <p
      v-for="warning in job?.warnings || []"
      :key="warning"
    >
      {{ warning }}
    </p>
    <p v-if="job?.status === 'READY' && !job.drafts.length">
      未识别到可核对的供应商名称，请核对原文是否包含公司全称及明确字段。
    </p>
    <template v-if="job?.drafts.length">
      <label class="supplier-draft-search">
        <span>查找供应商档案</span>
        <input
          v-model="supplierFilter"
          type="search"
          placeholder="输入供应商名称或编号"
        >
      </label>
      <p
        v-if="!filteredDrafts.length"
        role="status"
      >
        当前文档没有匹配的供应商档案。
      </p>
      <ul
        v-else
        class="supplier-draft-summary"
      >
        <li
          v-for="draft in filteredDrafts"
          :key="draft.id"
          :data-referenced-supplier="draft.id === referencedDraft?.id ? '' : undefined"
          :tabindex="draft.id === referencedDraft?.id ? -1 : undefined"
        >
          <strong>{{ draft.proposed.name }}</strong> · {{ draftLabels[draft.status] }}
          <span v-if="draft.status === 'PENDING' || draft.status === 'CONFIRMED'">
            · {{ draft.quote_id ? '已登记关联报价' : '未登记关联报价' }}
          </span>
          <span v-if="draft.supplier_name"> · {{ draft.supplier_name }}</span>
          <span v-if="draft.demo_data"> · TEST虚构资料</span>
          <RouterLink
            v-if="canReview && draft.status === 'PENDING'"
            :to="{path:'/suppliers',query:{draft:draft.id}}"
          >
            核对并关联
          </RouterLink>
        </li>
      </ul>
    </template>
    <div
      v-if="canManageAccess && reviewers.length"
      class="reviewer-access"
    >
      <label><span>指定采购员</span><select
        v-model="reviewerId"
        aria-label="指定采购员"
      ><option
        v-for="person in reviewers"
        :key="person.id"
        :value="person.id"
      >{{ person.username }}</option></select></label>
      <button
        class="secondary-button"
        type="button"
        :disabled="busy || !reviewer"
        @click="access"
      >
        {{ reviewer?.granted ? '撤销个人查看授权' : '授权查看本知识库并核对' }}
      </button>
      <p>授权包含本知识库的全部资料。原文仍按知识库权限查看；公共或原有角色授权保持原规则。</p>
    </div>
  </section>
</template>
