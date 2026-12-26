<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue"
import type { KnowledgeProgress } from "../api/types"
import { stageLabel } from "../knowledge"

const props = defineProps<{ document: KnowledgeProgress }>()
const now = ref(Date.now())
let timer: ReturnType<typeof setInterval> | undefined
const elapsed = computed(() => {
  const start = props.document.index_stats.started_at
  if (typeof start !== "string") return null
  const timestamp = Date.parse(start)
  return Number.isFinite(timestamp) ? Math.max(0, Math.floor((now.value - timestamp) / 1000)) : null
})
const total = computed(() => Number(props.document.index_stats.total_chunks || 0))
const completed = computed(() => Number(props.document.index_stats.completed_chunks || 0))
const written = computed(() => Number(props.document.index_stats.written_chunks || 0))
onMounted(() => { timer = setInterval(() => { now.value = Date.now() }, 1000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div
    class="index-progress"
    role="status"
    aria-live="polite"
  >
    <span class="index-progress-label"><span
      class="working-dot"
      aria-hidden="true"
    />{{ stageLabel(document.index_stage) }} · {{ document.index_progress }}%<span v-if="elapsed !== null"> · 已用 {{ elapsed }} 秒</span></span>
    <span v-if="document.index_stage === 'EMBEDDING' && total">已处理 {{ completed }} / {{ total }} 个片段（含缓存复用）</span>
    <span v-if="document.index_stage === 'WRITING' && total">已写入 {{ written }} / {{ total }} 个片段</span>
    <progress
      :value="document.index_progress"
      max="100"
      aria-label="文档索引进度"
    />
    <small v-if="document.index_stage === 'PARSING'">正在提取文档文字，请稍候…</small>
    <small v-else-if="document.index_stage === 'SPLITTING'">正在整理可检索片段，请稍候…</small>
  </div>
</template>
