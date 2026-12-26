<script setup lang="ts">
import { AlertCircle, X } from '@lucide/vue'
import { nextTick, ref, useId, watch } from 'vue'

const props = defineProps<{
  failure: { title: string; message: string; requestId?: string } | null
}>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLElement | null>(null)
const closeButton = ref<HTMLButtonElement | null>(null)
const titleId = useId()
const messageId = useId()
let previousFocus: HTMLElement | null = null

watch(() => props.failure, async failure => {
  if (failure) {
    previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick()
    closeButton.value?.focus()
  } else if (previousFocus?.isConnected) previousFocus.focus()
}, { immediate: true })

function trapFocus(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const buttons = [...(dialog.value?.querySelectorAll<HTMLButtonElement>('button') || [])]
  const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
  const next = event.shiftKey ? (index - 1 + buttons.length) % buttons.length : (index + 1) % buttons.length
  event.preventDefault()
  buttons[next]?.focus()
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="failure"
      class="dialog-backdrop request-error-backdrop"
      role="presentation"
      @click.self="emit('close')"
    >
      <section
        ref="dialog"
        class="request-error-dialog"
        role="alertdialog"
        aria-modal="true"
        :aria-labelledby="titleId"
        :aria-describedby="messageId"
        @keydown="trapFocus"
        @keydown.esc.prevent.stop="emit('close')"
      >
        <button
          ref="closeButton"
          type="button"
          class="icon-button dialog-close"
          aria-label="关闭错误提示"
          @click="emit('close')"
        >
          <X :size="18" />
        </button>
        <span class="request-error-icon"><AlertCircle :size="26" /></span>
        <h2 :id="titleId">
          {{ failure.title }}
        </h2>
        <p
          :id="messageId"
          class="request-error-message"
        >
          {{ failure.message }}
        </p>
        <p class="request-error-help">
          请根据提示处理后再重试。
        </p>
        <small
          v-if="failure.requestId"
          class="request-error-reference"
        >问题编号：{{ failure.requestId }}</small>
        <div class="dialog-actions">
          <button
            type="button"
            class="primary-button"
            @click="emit('close')"
          >
            返回检查
          </button>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.request-error-backdrop { z-index: 120; }
.request-error-dialog { position: relative; width: min(100%, 29rem); max-height: calc(100dvh - 2rem); overflow-y: auto; padding: 1.75rem; border: 1px solid var(--border-subtle); border-radius: 1rem; background: #fff; box-shadow: 0 1.5rem 5rem rgb(17 35 43 / 18%); }
.request-error-icon { display: grid; place-items: center; width: 3rem; height: 3rem; margin-bottom: 1.25rem; border-radius: .875rem; color: var(--danger); background: #fff0ef; }
h2 { margin: 0 0 1rem; font-size: 1.25rem; }
.request-error-message { margin: 0; padding: 1rem; border: 1px solid #f1d9d5; border-radius: .625rem; background: #fff8f7; color: var(--danger); line-height: 1.85; font-size: .875rem; white-space: pre-wrap; overflow-wrap: anywhere; }
.request-error-help { margin: 1rem 0 .5rem; color: var(--text-secondary); font-size: .8125rem; }
.request-error-reference { display: block; color: var(--text-secondary); font-size: .6875rem; overflow-wrap: anywhere; }
.dialog-actions { margin-top: 1.5rem; }
</style>
