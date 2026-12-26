<script setup lang="ts">
import { AlertTriangle, X } from '@lucide/vue'
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { api, ApiError } from '../api/client'
import { createIdempotencyKey } from '../api/idempotency'
import type { ProcurementAction, ProcurementActionRequest } from '../ui/procurementActions'

const props = defineProps<{ request: ProcurementActionRequest | null }>()
const emit = defineEmits<{ close: []; complete: [action: ProcurementAction, identifiers: string[]] }>()
const reason = ref(''), error = ref(''), busy = ref(false)
const headingId = useId(), reasonId = useId()
const dialog = ref<HTMLElement | null>(null)
const firstInput = ref<HTMLTextAreaElement | null>(null)
let previousFocus: HTMLElement | null = null
let operationKey = ''
const copy = computed(() => {
  const action = props.request?.action
  if (action === 'delete') return { title: props.request!.items.length > 1 ? '批量删除采购申请' : '删除采购申请', button: '确认删除', description: '仅允许删除本人草稿、已关闭、已取消、已驳回或已作废的申请。删除后不再显示在申请列表，审计记录保留。' }
  if (action === 'withdraw') return { title: '撤销采购申请', button: '确认撤销', description: '撤销后，当前未完成的审批任务将停止，申请变为已取消。需要修改时，可转回草稿编辑并重新提交审批。' }
  if (action === 'reopen') return { title: '转回草稿编辑', button: '转回草稿', description: '旧审批记录将保留，原候选方案和提交报告将清除。修改后需要重新分析、核对报告并提交审批。' }
  return { title: '申请作废', button: '提交作废审批', description: '将提交给申请人的直属上级审批，审批期间暂停采购执行。上级同意后才会标记为已作废；驳回则恢复已批准状态。' }
})
function close() { if (!busy.value) emit('close') }
function restoreFocus() { if (previousFocus?.isConnected) previousFocus.focus() }
watch(() => props.request, async request => {
  reason.value = ''; error.value = ''; operationKey = ''
  if (request) {
    previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick()
    if (request.action === 'void') firstInput.value?.focus()
    else dialog.value?.querySelector<HTMLButtonElement>('[data-cancel]')?.focus()
  } else restoreFocus()
}, { immediate: true })
onBeforeUnmount(restoreFocus)
function trapFocus(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const controls = [...(dialog.value?.querySelectorAll<HTMLElement>('button:not(:disabled),textarea:not(:disabled)') || [])]
  if (!controls.length) { event.preventDefault(); return }
  const index = controls.indexOf(document.activeElement as HTMLElement)
  if ((event.shiftKey && index <= 0) || (!event.shiftKey && index === controls.length - 1)) {
    event.preventDefault(); controls[event.shiftKey ? controls.length - 1 : 0]?.focus()
  }
}
async function submit() {
  const request = props.request
  if (!request || busy.value) return
  const item = request.items[0]!
  if (request.action === 'void' && reason.value.trim().length < 5) { error.value = '作废理由至少需要 5 个字符。'; firstInput.value?.focus(); return }
  busy.value = true; error.value = ''
  try {
    if (request.action === 'delete') {
      if (request.items.length === 1) await api.deleteProcurement(item.id, item.version)
      else await api.deleteProcurements(request.items.map(row => ({ id: row.id, version: row.version })))
    } else if (request.action === 'reopen') {
      await api.reopenProcurement(item.id, item.version)
    } else {
      operationKey ||= createIdempotencyKey()
      if (request.action === 'withdraw') await api.cancelProcurement(item.id, item.version, operationKey)
      else await api.requestProcurementVoid(item.id, item.version, reason.value.trim(), operationKey)
    }
    emit('complete', request.action, request.items.map(row => row.id))
    emit('close')
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '操作失败，请重试。' }
  finally { busy.value = false }
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="request"
      class="dialog-backdrop"
      role="presentation"
      @click.self="close"
    >
      <section
        ref="dialog"
        class="confirm-dialog procurement-action-dialog"
        role="alertdialog"
        aria-modal="true"
        :aria-labelledby="headingId"
        @keydown="trapFocus"
        @keydown.esc.prevent.stop="close"
      >
        <button
          class="icon-button dialog-close"
          type="button"
          aria-label="关闭"
          :disabled="busy"
          @click="close"
        >
          <X :size="18" />
        </button>
        <AlertTriangle
          class="dialog-warning"
          :size="26"
        />
        <h2 :id="headingId">
          {{ copy.title }}
        </h2>
        <p>{{ copy.description }}</p>
        <div class="procurement-action-targets">
          <strong>已选 {{ request.items.length }} 条申请</strong><ul>
            <li
              v-for="item in request.items"
              :key="item.id"
            >
              {{ item.title }}
            </li>
          </ul>
        </div>
        <label
          v-if="request.action === 'void'"
          :for="reasonId"
          class="procurement-void-reason"
        ><span>作废理由（5–500 字）</span><textarea
          :id="reasonId"
          ref="firstInput"
          v-model="reason"
          rows="4"
          maxlength="500"
          :disabled="busy"
        /></label>
        <p
          v-if="error"
          class="inline-error"
          role="alert"
        >
          {{ error }}
        </p>
        <div class="dialog-actions">
          <button
            data-cancel
            type="button"
            class="secondary-button"
            :disabled="busy"
            @click="close"
          >
            取消
          </button><button
            type="button"
            :class="request.action === 'reopen' ? 'primary-button' : 'danger-button'"
            :disabled="busy"
            @click="submit"
          >
            {{ busy ? '处理中…' : copy.button }}
          </button>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.procurement-action-dialog { max-height: calc(100dvh - 2rem); overflow: auto; }
.procurement-action-targets { margin: 1rem 0; padding: .875rem 1rem; border-radius: .5rem; background: #f4f7f8; font-size: .8125rem; }
.procurement-action-targets ul { max-height: 9rem; overflow: auto; margin: .625rem 0 0; padding-left: 1.25rem; color: var(--text-secondary); line-height: 1.8; }
.procurement-void-reason { display: grid; gap: .5rem; font-size: .8125rem; }
.dialog-actions { flex-wrap: wrap; margin-top: 1.25rem; }
@media (min-width: 40rem) { .procurement-action-dialog { width: min(100%, 32rem); } }
</style>
