<script setup lang="ts">
import { computed, watch } from "vue"
import type { IndexSettings, SplitMode } from "../api/types"
import { splitLabel } from "../knowledge"

const model = defineModel<IndexSettings>({ required: true })
defineProps<{ disabled?: boolean }>()
const modes: SplitMode[] = ["recursive", "fixed", "overlap", "paragraph", "semantic"]
const usesOverlap = computed(() => ["recursive", "overlap", "legacy"].includes(model.value.split_mode))
watch(() => model.value.chunk_size, size => {
  if (model.value.chunk_overlap >= size) model.value.chunk_overlap = Math.max(0, size - 1)
})
watch(() => model.value.split_mode, () => {
  if (!usesOverlap.value) model.value.chunk_overlap = 0
})
</script>

<template>
  <fieldset
    class="split-settings"
    :disabled="disabled"
  >
    <legend>文档切分设置</legend>
    <label>切分方式<select v-model="model.split_mode"><option
      v-if="model.split_mode === 'legacy'"
      value="legacy"
    >原有切分</option><option
      v-for="mode in modes"
      :key="mode"
      :value="mode"
    >{{ splitLabel(mode) }}</option></select></label>
    <label>片段长度（字符）<input
      v-model.number="model.chunk_size"
      type="number"
      min="100"
      max="4000"
      step="1"
      required
    ></label>
    <label>重叠长度（字符）<input
      v-model.number="model.chunk_overlap"
      type="number"
      min="0"
      :max="Math.min(1000, model.chunk_size - 1)"
      :disabled="!usesOverlap"
      required
    ></label>
    <label v-if="model.split_mode === 'semantic'">语义边界阈值<input
      v-model.number="model.semantic_threshold"
      type="number"
      min="0"
      max="1"
      step="0.05"
      required
    ></label>
    <p v-if="model.split_mode === 'semantic'">
      使用本地 Ollama 句向量识别主题变化，需要额外向量计算；语义切分不添加重叠。
    </p>
    <p v-else-if="!usesOverlap">
      此方式不添加重叠。所有方式保留页码，并限制片段最大长度。
    </p>
    <p v-else>
      递归切分依次尝试段落、换行和标点；重叠长度为目标值。重叠窗口按固定步长滑动。
    </p>
  </fieldset>
</template>
