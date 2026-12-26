<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue"
import { ShieldCheck, Trash2, X } from "@lucide/vue"
import { api, ApiError } from "../api/client"
import type { KnowledgeChangeAction } from "../api/types"
import { knowledgeChangeLabel } from "../knowledge"

const props = defineProps<{
  target: { id: string; name: string; action: KnowledgeChangeAction | "DELETE_PRIVATE"; documentId?: string; documentName?: string } | null
}>()
const emit = defineEmits<{ close: []; saved: [message: string] }>()
const dialog = ref<HTMLDialogElement | null>(null)
const reason = ref("")
const error = ref("")
const busy = ref(false)
const direct = computed(() => props.target?.action === "DELETE_PRIVATE")
const label = computed(() => direct.value ? "删除知识库" : knowledgeChangeLabel(props.target?.action || ""))
function close() { if (!busy.value) emit("close") }
watch(() => props.target, async target => {
  reason.value = ""; error.value = ""
  await nextTick()
  if (target && !dialog.value?.open) dialog.value?.showModal()
  else if (!target && dialog.value?.open) dialog.value.close()
}, { immediate: true })
async function submit() {
  const target = props.target
  if (!target || busy.value || (!direct.value && reason.value.trim().length < 2)) return
  busy.value = true; error.value = ""
  try {
    let message: string
    if (target.action === "DELETE_PRIVATE") {
      await api.deleteKnowledgeCollection(target.id)
      message = `已删除私人知识库《${target.name}》，文件与索引正在后台清理。`
    } else {
      const request = await api.applyKnowledgeChange(target.id, target.action, reason.value.trim(), target.documentId)
      message = `申请已提交给部门领导 ${request.approver_name}，批准后才会${label.value}。`
    }
    emit("saved", message); emit("close")
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : "操作失败，请稍后重试" }
  finally { busy.value = false }
}
</script>

<template>
  <dialog
    ref="dialog"
    class="library-dialog knowledge-change-dialog"
    aria-labelledby="knowledge-change-title"
    @cancel.prevent="close"
  >
    <button
      class="icon-button dialog-close"
      type="button"
      aria-label="关闭申请弹窗"
      :disabled="busy"
      @click="close"
    >
      <X :size="18" />
    </button>
    <component
      :is="direct ? Trash2 : ShieldCheck"
      :size="25"
      class="change-dialog-icon"
    />
    <h2 id="knowledge-change-title">
      {{ direct ? label : `申请${label}` }}
    </h2>
    <p class="change-target">
      {{ target?.name }}<template v-if="target?.documentName">
        / {{ target.documentName }}
      </template>
    </p>
    <p class="library-readonly-note">
      {{ direct ? '此知识库从未公开，你可以直接删除。删除后无法继续访问其中的文档。' : target?.action === 'WITHDRAW_PUBLICATION' ? '需由本部门上级领导审批。待审期间知识库保持公开和可检索；批准后转为私人，才可继续编辑。' : '已公开或曾公开的资料需由本部门上级领导审批。待审或驳回均保留资料，批准后才执行删除。' }}
    </p>
    <p
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p>
    <form
      v-if="target"
      class="library-inline-form publication-form"
      @submit.prevent="submit"
    >
      <label v-if="!direct">申请原因<textarea
        v-model="reason"
        autofocus
        required
        minlength="2"
        maxlength="1000"
        rows="3"
        placeholder="请说明原因，供部门领导审核"
      /></label>
      <div class="library-toolbar-actions">
        <button
          :class="direct ? 'danger-button' : 'primary-button'"
          type="submit"
          :disabled="busy || (!direct && reason.trim().length < 2)"
        >
          {{ busy ? '处理中…' : direct ? '确认删除知识库' : '提交领导审批' }}
        </button>
        <button
          class="secondary-button"
          type="button"
          :disabled="busy"
          @click="close"
        >
          取消
        </button>
      </div>
    </form>
  </dialog>
</template>
