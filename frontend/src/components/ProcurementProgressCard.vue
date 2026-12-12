<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, ApiError } from '../api/client'
import type { ChatMessage, ChatTurn, Page, ProgressPurchase } from '../api/types'
import MoneyDisplay from './MoneyDisplay.vue'

const props = defineProps<{ message: ChatMessage; disabled?: boolean }>()
const emit = defineEmits<{ turn: [value: ChatTurn]; update: [value: ChatMessage]; busy: [value: boolean] }>()
const progress = computed(() => props.message.payload_json!.progress!)
const listing = ref<Page<ProgressPurchase>>(progress.value.selection || { items: [], total: 0, page: 1, page_size: 10 })
const selected = ref<string[]>([]), busy = ref(false), error = ref('')
const locallyConfirmed = ref(false)
const confirmedRequests = ref<ProgressPurchase[]>([])
const selectionConsumed = computed(() => locallyConfirmed.value || props.message.status === 'CONFIRMED' || Boolean(progress.value.selection_confirmed_at))
const submittedRequests = computed(() => progress.value.selected_requests || confirmedRequests.value)
const taskLabels: Record<string, string> = { WAITING: '尚未轮到', PENDING: '待审批', APPROVED: '已通过', REJECTED: '已驳回', SKIPPED: '已跳过' }
watch(() => props.message.id, () => { selected.value = []; locallyConfirmed.value = false; confirmedRequests.value = []; error.value = ''; listing.value = progress.value.selection || listing.value })
const locked = computed(() => busy.value || props.disabled)
function timestamp(value: string) { return new Date(value).toLocaleString('zh-CN', { hour12: false }) }
async function perform(action: () => Promise<void>) {
  if (locked.value) return
  busy.value = true; error.value = ''; emit('busy', true)
  try { await action() }
  catch (caught) {
    if (caught instanceof ApiError && caught.code === 'PROGRESS_SELECTION_CONFIRMED') locallyConfirmed.value = true
    error.value = caught instanceof ApiError ? caught.message : '操作失败，请重试。'
  }
  finally { busy.value = false; emit('busy', false) }
}
async function loadPage(page: number) {
  if (selectionConsumed.value) return
  await perform(async () => { listing.value = await api.progressCandidates(props.message.id, page) })
}
async function confirm() {
  if (selectionConsumed.value || !selected.value.length) return
  await perform(async () => {
    const turn = await api.confirmProgress(props.message.id, selected.value)
    locallyConfirmed.value = true
    confirmedRequests.value = turn.assistant_message.payload_json?.progress?.reports || []
    if (turn.source_message) emit('update', turn.source_message)
    emit('turn', turn)
  })
}
async function decide(action: 'SEND' | 'SKIP') {
  await perform(async () => { emit('update', await api.decideReminder(props.message.id, action)) })
}
</script>

<template>
  <section
    class="progress-card"
    aria-label="采购申请进度"
  >
    <template v-if="progress.phase === 'SELECT' && selectionConsumed">
      <h3>已提交查询</h3>
      <p
        class="progress-muted"
        role="status"
      >
        本次选择已提交，不能重新选择或再次提交。如需再次查询，请发送新的查询请求。
      </p>
      <article
        v-for="row in submittedRequests"
        :key="row.id"
        class="progress-report"
      >
        <strong>{{ row.title }}</strong>
        <small>{{ row.id }} · {{ row.category }} · {{ row.quantity }} 件 · <MoneyDisplay :value="row.total_budget" /></small>
      </article>
    </template>
    <template v-else-if="progress.phase === 'SELECT'">
      <h3>选择要查询的采购申请</h3>
      <p class="progress-muted">
        共 {{ listing.total }} 条申请，按创建时间倒序排列。可跨页选择，已选 {{ selected.length }} 条。
      </p>
      <label
        v-for="row in listing.items"
        :key="row.id"
        class="progress-choice"
      >
        <input
          v-model="selected"
          type="checkbox"
          :value="row.id"
          :disabled="locked || (selected.length >= 100 && !selected.includes(row.id))"
          :aria-label="`查询申请：${row.title}`"
        >
        <span><strong>{{ row.title }}</strong><small>{{ row.id }} · {{ row.category }} · {{ row.quantity }} 件 · <MoneyDisplay :value="row.total_budget" /> · {{ timestamp(row.created_at) }}</small></span>
      </label>
      <p v-if="!listing.total">
        暂无采购申请。
      </p>
      <div
        v-if="listing.total > listing.page_size"
        class="progress-actions"
      >
        <button
          class="secondary-button"
          :disabled="locked || listing.page <= 1"
          @click="loadPage(listing.page - 1)"
        >
          上一页
        </button>
        <span>第 {{ listing.page }} / {{ Math.ceil(listing.total / listing.page_size) }} 页</span>
        <button
          class="secondary-button"
          :disabled="locked || listing.page * listing.page_size >= listing.total"
          @click="loadPage(listing.page + 1)"
        >
          下一页
        </button>
      </div>
      <button
        v-if="listing.total"
        class="primary-button"
        :disabled="locked || !selected.length"
        @click="confirm"
      >
        {{ busy ? '正在查询…' : '确认并查询进度' }}
      </button>
    </template>
    <template v-else>
      <h3>采购申请进度</h3>
      <p class="progress-muted">
        查询时间：{{ timestamp(progress.queried_at!) }}。如需再次查询，请发送新的查询请求。
      </p>
      <article
        v-for="report in progress.reports"
        :key="report.id"
        class="progress-report"
      >
        <strong>{{ report.title }}</strong>
        <p>{{ report.status_note }}</p>
        <ol
          v-if="report.tasks.length"
          class="progress-timeline"
        >
          <li
            v-for="task in report.tasks"
            :key="task.id"
          >
            <strong>第 {{ task.stage }} 级 · {{ task.assignee_name }} · {{ taskLabels[task.status] || task.status }}</strong>
            <small v-if="task.decided_at">处理时间：{{ timestamp(task.decided_at) }}</small>
            <small v-else-if="task.status === 'PENDING'">进入当前节点：{{ timestamp(task.updated_at) }}</small>
            <p v-if="task.comment">
              审批意见：{{ task.comment }}
            </p>
          </li>
        </ol>
        <RouterLink :to="`/procurements/${report.id}`">
          查看采购申请
        </RouterLink>
      </article>
      <div
        v-if="progress.reminders?.length"
        class="progress-reminders"
      >
        <h4>站内信预览</h4>
        <article
          v-for="reminder in progress.reminders"
          :key="reminder.task_id"
          class="progress-preview"
        >
          <strong>收件人：{{ reminder.recipient_name }}</strong>
          <p>{{ reminder.title }}</p><p>{{ reminder.content }}</p>
        </article>
        <p
          v-if="progress.reminder_decision"
          role="status"
        >
          {{ progress.reminder_decision === 'SEND' ? '站内信已发送至以上审批人的收件箱。' : '已选择暂不通知，未发送站内信。' }}
        </p>
      </div>
      <p
        v-else
        class="progress-muted"
      >
        当前没有可通知的待审批人。
      </p>
      <div
        v-if="progress.reminders?.length && !progress.reminder_decision"
        class="progress-actions progress-report-actions"
        role="group"
        aria-label="进度与通知操作"
      >
        <template v-if="progress.reminders?.length && !progress.reminder_decision">
          <button
            class="primary-button"
            :disabled="locked"
            @click="decide('SEND')"
          >
            确认发送站内信
          </button>
          <button
            class="secondary-button"
            :disabled="locked"
            @click="decide('SKIP')"
          >
            暂不通知
          </button>
        </template>
      </div>
    </template>
    <p
      v-if="error"
      class="form-error"
      role="alert"
    >
      {{ error }}
    </p>
  </section>
</template>

<style scoped>
.progress-card { margin-top: 16px; padding: 20px; border: 1px solid var(--line, #d9e4df); border-radius: 16px; background: var(--surface, #fff); max-width: 100%; }
h3, h4 { margin: 0 0 12px; }
.progress-muted, small { color: var(--text-muted, #63736d); font-size: 13px; }
.progress-choice { display: flex; gap: 12px; padding: 14px 0; border-bottom: 1px solid #e9eeeb; cursor: pointer; }
.progress-choice input { align-self: flex-start; margin-top: 4px; }
.progress-choice span { min-width: 0; }
.progress-choice small, .progress-timeline small { display: block; overflow-wrap: anywhere; margin-top: 5px; }
.progress-report, .progress-preview { margin: 14px 0; padding: 16px; background: #f5f8f6; border-radius: 10px; }
.progress-timeline { padding-left: 22px; }
.progress-timeline li { margin: 12px 0; }
.progress-preview p { white-space: pre-wrap; overflow-wrap: anywhere; }
.progress-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin: 16px 0; }
.progress-card > button { margin-top: 12px; }
.progress-report-actions { flex-wrap: nowrap; margin-bottom: 0; padding-top: 1rem; border-top: 1px solid var(--border-subtle); }
.progress-report-actions > button { flex: 0 0 auto; }
@media (max-width: 600px) { .progress-card { padding: 14px; } .progress-report-actions { flex-wrap: wrap; } }
</style>
