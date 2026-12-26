<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Trash2, X } from '@lucide/vue'
import { api, ApiError } from '../api/client'
import type { KnowledgeCategory } from '../api/types'

const props = defineProps<{ target: KnowledgeCategory | null; parentName: string }>()
const emit = defineEmits<{ close: []; deleted: [category: KnowledgeCategory] }>()
const dialog = ref<HTMLDialogElement | null>(null)
const busy = ref(false)
const error = ref('')
const destination = computed(() => props.target?.parent_id ? `上级分类《${props.parentName}》` : '“通用资料”')
watch(() => props.target, async target => {
  error.value = ''
  await nextTick()
  if (target && !dialog.value?.open) dialog.value?.showModal()
  else if (!target && dialog.value?.open) dialog.value.close()
}, { immediate: true })
function close() { if (!busy.value) emit('close') }
async function submit() {
  if (!props.target || busy.value) return
  const category = props.target
  busy.value = true; error.value = ''
  try {
    await api.deleteKnowledgeCategory(category.id)
    emit('deleted', category); emit('close')
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : '分类删除失败，请稍后重试'
  } finally { busy.value = false }
}
</script>

<template>
  <dialog
    ref="dialog"
    class="library-dialog category-delete-dialog"
    aria-labelledby="category-delete-title"
    aria-describedby="category-delete-description"
    @cancel.prevent="close"
  >
    <button
      type="button"
      class="icon-button dialog-close"
      aria-label="关闭分类删除弹窗"
      :disabled="busy"
      @click="close"
    >
      <X :size="18" />
    </button>
    <Trash2
      :size="25"
      class="dialog-warning"
    />
    <h2 id="category-delete-title">
      确认删除分类？
    </h2>
    <p class="category-delete-name">
      {{ target?.is_system ? '公共分类' : '个人分类' }}：{{ target?.name }}
    </p>
    <div id="category-delete-description">
      <p>分类删除后不可恢复。其中的知识库和文档会保留，知识库移至{{ destination }}。</p>
      <p>子分类将向上移动一级，同名时自动编号；历史对话和已选知识库会保留。</p>
    </div>
    <p
      v-if="error"
      role="alert"
      class="inline-error"
    >
      {{ error }}
    </p>
    <form
      v-if="target"
      class="dialog-actions"
      @submit.prevent="submit"
    >
      <button
        autofocus
        type="button"
        class="secondary-button"
        :disabled="busy"
        @click="close"
      >
        取消
      </button>
      <button
        type="submit"
        class="danger-button"
        :disabled="busy"
      >
        {{ busy ? '正在删除…' : '确认删除分类' }}
      </button>
    </form>
  </dialog>
</template>
