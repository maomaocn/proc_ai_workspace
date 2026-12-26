<script setup lang="ts">
import { ChevronLeft, ChevronRight, FilePlus2, Search, Trash2 } from "@lucide/vue"
import { computed, onMounted, onUnmounted, ref, watch } from "vue"
import { useRoute, useRouter } from 'vue-router'

import { api, ApiError } from "../api/client"
import type { Procurement, PurchaseStatus } from "../api/types"
import MoneyDisplay from "../components/MoneyDisplay.vue"
import { auth } from "../auth/store"
import ProcurementActionDialog from '../components/ProcurementActionDialog.vue'
import { canDeletePurchase, canEditPurchase, type ProcurementAction, type ProcurementActionRequest } from '../ui/procurementActions'

const items = ref<Procurement[]>([])
const loading = ref(true)
const error = ref("")
const hasLoaded = ref(false)
const total = ref(0)
const route = useRoute()
const router = useRouter()
const pageSizes = [10, 20, 50, 100]
type ListOptions = { page: number; pageSize: number; query: string; status: string }
const isProcurement = computed(() => auth.user.value?.roles.includes("PROCUREMENT"))

const statusLabels: Record<PurchaseStatus, string> = {
  DRAFT: "草稿",
  SUBMITTED: "已提交",
  PENDING_APPROVAL: "审批中",
  APPROVED: "已批准",
  REJECTED: "已驳回",
  ORDERED: "已下单",
  RECEIVED: "已收货",
  CLOSED: "已关闭",
  CANCELLED: "已取消",
  VOID_PENDING: "作废待审批",
  VOIDED: "已作废",
}
const selected = ref<Record<string, Procurement>>({})
const actionRequest = ref<ProcurementActionRequest | null>(null)
const success = ref('')
const selectedItems = computed(() => Object.values(selected.value))
const deletablePage = computed(() => items.value.filter(item => canDeletePurchase(item, auth.user.value?.id)))
const allPageSelected = computed(() => Boolean(deletablePage.value.length) && deletablePage.value.every(item => selected.value[item.id]))
function toggleSelection(item: Procurement, checked: boolean) {
  if (!canDeletePurchase(item, auth.user.value?.id)) return
  if (checked && selectedItems.value.length >= 100 && !selected.value[item.id]) return
  if (checked) selected.value = { ...selected.value, [item.id]: item }
  else { const next = { ...selected.value }; delete next[item.id]; selected.value = next }
}
function togglePage(checked: boolean) { deletablePage.value.forEach(item => toggleSelection(item, checked)) }
function openAction(action: ProcurementAction, targets: Procurement[]) {
  if (loading.value || actionRequest.value || !targets.length) return
  actionRequest.value = { action, items: [...targets] }
}
async function edit(item: Procurement) {
  if (item.status === 'DRAFT') await router.push(`/procurements/${item.id}?edit=1`)
  else openAction('reopen', [item])
}
async function actionComplete(action: ProcurementAction, identifiers: string[]) {
  actionRequest.value = null
  if (action === 'reopen') { await router.push(`/procurements/${identifiers[0]}?edit=1`); return }
  if (action === 'delete') selected.value = Object.fromEntries(Object.entries(selected.value).filter(([id]) => !identifiers.includes(id)))
  success.value = action === 'delete' ? `已删除 ${identifiers.length} 条采购申请。` : action === 'void' ? '作废申请已提交直属上级审批，审批期间暂停采购执行。' : '申请已撤销，需要修改时可转回草稿重新报批。'
  await load(current.value)
}

function routeOptions(): ListOptions {
  const positive = (value: unknown, fallback: number) => typeof value === 'string' && /^\d+$/.test(value) && Number.isSafeInteger(Number(value)) && Number(value) > 0 ? Number(value) : fallback
  const requestedSize = positive(route.query.page_size, 10)
  return {
    page: positive(route.query.page, 1),
    pageSize: pageSizes.includes(requestedSize) ? requestedSize : 10,
    query: typeof route.query.query === 'string' ? route.query.query.trim().slice(0, 160) : '',
    status: typeof route.query.status === 'string' && Object.prototype.hasOwnProperty.call(statusLabels, route.query.status) ? route.query.status : '',
  }
}
const current = ref<ListOptions>(routeOptions())
const query = ref(current.value.query)
const status = ref(current.value.status)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / current.value.pageSize)))
const rangeStart = computed(() => items.value.length ? (current.value.page - 1) * current.value.pageSize + 1 : 0)
const rangeEnd = computed(() => items.value.length ? rangeStart.value + items.value.length - 1 : 0)
const filtered = computed(() => Boolean(current.value.query || current.value.status))
const pageNumbers = computed(() => {
  const count = pageCount.value
  if (count <= 7) return Array.from({ length: count }, (_, index) => index + 1)
  const pages = [1]
  const start = Math.max(2, Math.min(current.value.page - 1, count - 4))
  const end = Math.min(count - 1, Math.max(current.value.page + 1, 5))
  for (let value = start; value <= end; value++) pages.push(value)
  pages.push(count)
  const result: (number | string)[] = []
  pages.forEach((value, index) => {
    if (index && value - pages[index - 1]! > 1) result.push(`gap-${value}`)
    result.push(value)
  })
  return result
})
let revision = 0
let lastAttempt = { ...current.value }

async function load(options: ListOptions): Promise<void> {
  if (options.query !== current.value.query || options.status !== current.value.status) selected.value = {}
  const request = ++revision
  let requested = { ...options }
  lastAttempt = requested
  loading.value = true
  error.value = ""
  try {
    for (;;) {
      const params = new URLSearchParams({ page: String(requested.page), page_size: String(requested.pageSize) })
      if (requested.query) params.set('query', requested.query)
      if (requested.status) params.set('status', requested.status)
      const result = await api.procurements(params.toString())
      if (request !== revision) return
      const lastPage = Math.max(1, Math.ceil(result.total / requested.pageSize))
      if (requested.page > lastPage) {
        requested = { ...requested, page: lastPage }; lastAttempt = requested; continue
      }
      items.value = result.items
      const nextSelection = { ...selected.value }
      for (const item of result.items) {
        if (nextSelection[item.id] && (nextSelection[item.id]!.version !== item.version || !canDeletePurchase(item, auth.user.value?.id))) delete nextSelection[item.id]
      }
      selected.value = nextSelection
      total.value = result.total
      current.value = { ...requested, page: result.page, pageSize: result.page_size }
      hasLoaded.value = true
      void router.replace({ query: { ...route.query, page: String(current.value.page), page_size: String(current.value.pageSize), query: current.value.query || undefined, status: current.value.status || undefined } }).catch(() => {})
      break
    }
  } catch (caught) {
    if (request !== revision) return
    error.value = caught instanceof ApiError ? caught.message : "无法读取采购申请"
  } finally {
    if (request === revision) loading.value = false
  }
}
function search() { void load({ page: 1, pageSize: current.value.pageSize, query: query.value.trim(), status: status.value }) }
function goPage(page: number) {
  if (!loading.value && page !== current.value.page && page >= 1 && page <= pageCount.value) void load({ ...current.value, page })
}
async function changePageSize(event: Event) {
  const input = event.target as HTMLSelectElement
  const size = Number(input.value)
  if (!loading.value && pageSizes.includes(size)) await load({ ...current.value, page: 1, pageSize: size })
  input.value = String(current.value.pageSize)
}
watch(() => route.query, () => {
  const requested = routeOptions()
  if (JSON.stringify(requested) === JSON.stringify(current.value)) return
  query.value = requested.query; status.value = requested.status
  void load(requested)
})
onMounted(() => { void load(current.value) })
onUnmounted(() => { revision++ })
</script>

<template>
  <div class="business-page">
    <header class="business-header">
      <div>
        <p class="overline">
          PURCHASE REQUESTS
        </p>
        <h1>{{ isProcurement ? "采购申请与履约" : "采购申请" }}</h1>
        <p>{{ isProcurement ? "查看本人申请和已授权的模拟履约单据。" : "管理采购需求、核对候选方案，并跟进申请与审批进度。" }}</p>
      </div>
      <div class="header-actions">
        <button
          type="button"
          class="secondary-button"
          :disabled="loading || !selectedItems.length"
          @click="openAction('delete', selectedItems)"
        >
          <Trash2 :size="16" />批量删除<span v-if="selectedItems.length">（{{ selectedItems.length }}）</span>
        </button><RouterLink
          class="primary-button"
          to="/procurements/new"
        >
          <FilePlus2 :size="17" />
          新建采购草稿
        </RouterLink>
      </div>
    </header>

    <form
      class="filter-bar"
      @submit.prevent="search"
    >
      <label>
        <span>关键字</span>
        <input
          v-model="query"
          maxlength="160"
          placeholder="标题或品类"
        >
      </label>
      <label>
        <span>状态</span>
        <select
          v-model="status"
          aria-label="状态"
        >
          <option value="">全部状态</option>
          <option value="DRAFT">草稿</option>
          <option value="SUBMITTED">已提交</option>
          <option value="PENDING_APPROVAL">审批中</option>
          <option value="APPROVED">已批准</option>
          <option value="REJECTED">已驳回</option>
          <option value="ORDERED">已下单</option>
          <option value="RECEIVED">已收货</option>
          <option value="CLOSED">已关闭</option>
          <option value="CANCELLED">已取消</option>
          <option value="VOID_PENDING">作废待审批</option>
          <option value="VOIDED">已作废</option>
        </select>
      </label>
      <button
        class="secondary-button"
        type="submit"
      >
        <Search :size="16" />
        查询
      </button>
    </form>
    <p
      v-if="success"
      class="inline-success"
      role="status"
    >
      {{ success }}
    </p>
    <div
      v-if="selectedItems.length"
      class="procurement-selection-bar"
    >
      <span>已选 {{ selectedItems.length }} 条可删除申请，可跨页选择，最多 100 条</span><button
        class="text-button"
        type="button"
        @click="selected = {}"
      >
        清空选择
      </button>
    </div>

    <div
      v-if="error"
      class="inline-error"
      role="alert"
    >
      <span>{{ error }}{{ hasLoaded ? '，当前保留上次加载的结果。' : '' }}</span>
      <button
        class="secondary-button"
        type="button"
        :disabled="loading"
        @click="load(lastAttempt)"
      >
        重试
      </button>
    </div>
    <div
      v-if="loading"
      class="business-state"
    >
      正在加载采购申请...
    </div>
    <div
      v-else-if="hasLoaded && items.length === 0"
      class="business-state"
    >
      <h2>{{ filtered ? '没有符合条件的采购申请' : '暂无采购申请' }}</h2>
      <p>{{ filtered ? '请调整关键字或状态后重新查询。' : '可以手工创建草稿，也可以在 AI 采购助手中确认结构化需求。' }}</p>
    </div>
    <div
      v-else-if="hasLoaded"
      class="table-scroll"
    >
      <table class="business-table">
        <thead>
          <tr>
            <th class="procurement-selection-cell">
              <input
                type="checkbox"
                aria-label="选择本页可删除申请"
                :checked="allPageSelected"
                :indeterminate="!allPageSelected && deletablePage.some(item => selected[item.id])"
                :disabled="loading || !deletablePage.length"
                @change="togglePage(($event.target as HTMLInputElement).checked)"
              >
            </th>
            <th>申请</th>
            <th>申请人</th>
            <th>数量</th>
            <th>预算</th>
            <th>状态</th>
            <th>更新时间</th>
            <th class="procurement-operations-column">
              操作
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in items"
            :key="item.id"
          >
            <td class="procurement-selection-cell">
              <input
                type="checkbox"
                :aria-label="`选择申请：${item.title}`"
                :checked="Boolean(selected[item.id])"
                :disabled="loading || !canDeletePurchase(item, auth.user.value?.id)"
                :title="canDeletePurchase(item, auth.user.value?.id) ? '选择待删除申请' : '仅可选择本人草稿、已关闭、已取消、已驳回或已作废的申请'"
                @change="toggleSelection(item, ($event.target as HTMLInputElement).checked)"
              >
            </td>
            <td>
              <RouterLink :to="`/procurements/${item.id}`">
                {{ item.title }}
              </RouterLink>
              <small>{{ item.category }}</small>
            </td>
            <td>{{ item.requester.username }}</td>
            <td>{{ item.quantity }}</td>
            <td><MoneyDisplay :value="item.total_budget" /></td>
            <td><span :class="['status-badge', item.status.toLowerCase()]">{{ statusLabels[item.status] }}</span></td>
            <td>{{ new Date(item.updated_at).toLocaleString("zh-CN", { hour12: false }) }}</td>
            <td class="procurement-operations-column">
              <div class="procurement-row-actions">
                <RouterLink :to="`/procurements/${item.id}`">
                  查看
                </RouterLink>
                <button
                  v-if="canEditPurchase(item, auth.user.value?.id)"
                  type="button"
                  :disabled="loading"
                  @click="edit(item)"
                >
                  编辑
                </button>
                <button
                  v-if="item.requester_id === auth.user.value?.id && item.status === 'PENDING_APPROVAL'"
                  type="button"
                  :disabled="loading"
                  @click="openAction('withdraw', [item])"
                >
                  撤销
                </button>
                <button
                  v-if="item.requester_id === auth.user.value?.id && item.status === 'APPROVED'"
                  type="button"
                  :disabled="loading"
                  @click="openAction('void', [item])"
                >
                  申请作废
                </button>
                <button
                  v-if="canDeletePurchase(item, auth.user.value?.id)"
                  class="is-danger"
                  type="button"
                  :disabled="loading"
                  @click="openAction('delete', [item])"
                >
                  删除
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <section
      v-if="hasLoaded"
      class="list-pagination"
      aria-label="采购申请分页"
      :aria-busy="loading"
    >
      <div class="pagination-summary">
        <span aria-live="polite">共 {{ total }} 条 · 第 {{ rangeStart }}–{{ rangeEnd }} 条</span>
        <label>每页条数<select
          aria-label="每页条数"
          :value="current.pageSize"
          :disabled="loading"
          @change="changePageSize"
        ><option
          v-for="size in pageSizes"
          :key="size"
          :value="size"
        >{{ size }} 条</option></select></label>
      </div>
      <nav
        class="pagination-pages"
        aria-label="采购申请页码"
      >
        <button
          type="button"
          class="pagination-button"
          :disabled="loading || current.page <= 1"
          @click="goPage(current.page - 1)"
        >
          <ChevronLeft :size="16" />上一页
        </button>
        <template
          v-for="value in pageNumbers"
          :key="value"
        >
          <button
            v-if="typeof value === 'number'"
            type="button"
            class="pagination-button pagination-number"
            :aria-label="`第 ${value} 页`"
            :aria-current="value === current.page ? 'page' : undefined"
            :disabled="loading || value === current.page"
            @click="goPage(value)"
          >
            {{ value }}
          </button>
          <span
            v-else
            class="pagination-gap"
            aria-hidden="true"
          >…</span>
        </template>
        <button
          type="button"
          class="pagination-button"
          :disabled="loading || current.page >= pageCount"
          @click="goPage(current.page + 1)"
        >
          下一页<ChevronRight :size="16" />
        </button>
      </nav>
    </section>
    <ProcurementActionDialog
      :request="actionRequest"
      @close="actionRequest = null"
      @complete="actionComplete"
    />
  </div>
</template>

<style scoped>
.business-table .procurement-selection-cell { width: 2.75rem; min-width: 2.75rem; max-width: 2.75rem; padding-inline: .5rem; text-align: center; }
.business-table td:nth-child(2) { min-width: 11rem; max-width: 22rem; overflow-wrap: anywhere; }
.business-table td:nth-child(6) { min-width: 5.5rem; white-space: nowrap; }
.procurement-operations-column { position: sticky; right: 0; min-width: 11rem; background: #fff; box-shadow: -.25rem 0 .5rem rgb(25 44 52 / 3%); }
th.procurement-operations-column { background: #f7f9fa; }
.procurement-row-actions { display: flex; align-items: center; flex-wrap: wrap; gap: .375rem .75rem; }
.procurement-row-actions > button, .procurement-row-actions > a { min-height: 2rem; padding: .125rem 0; border: 0; background: transparent; color: var(--accent-strong, #0f766e); font-size: .8125rem; font-weight: 600; white-space: nowrap; cursor: pointer; }
.procurement-row-actions > .is-danger { color: var(--danger); }
.procurement-row-actions > button:disabled { opacity: .5; cursor: wait; }
.procurement-selection-bar { display: flex; justify-content: space-between; gap: 1rem; align-items: center; margin-bottom: 1rem; padding: .75rem 1rem; border: 1px solid #cee2dd; border-radius: .625rem; background: #edf6f3; font-size: .8125rem; }
</style>
