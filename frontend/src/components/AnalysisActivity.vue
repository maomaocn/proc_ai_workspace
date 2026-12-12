<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue"
import { LoaderCircle } from "@lucide/vue"
import { analysisAgents, analysisAgentLabels, analysisErrorLabels, type AnalysisAgent, type ProcurementAnalysis } from "../api/types"

const props = defineProps<{ analysis: ProcurementAnalysis; live: boolean }>()
const now = ref(Date.now())
let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => { timer = setInterval(() => { now.value = Date.now() }, 1000) })
onUnmounted(() => clearInterval(timer))
const phaseLabels: Record<string, string> = {
  READING_EVIDENCE: "正在读取需求与授权资料",
  SEARCHING_SUPPLIER: "正在联网检索供应商公开资料",
  FETCHING_MARKET: "正在检索市场报价并核实商品页面",
  GENERATING: "本地 Ollama 正在流式生成结论",
  VALIDATING: "正在校验结论格式与来源引用",
}
const stage = computed(() =>
  (analysisAgentLabels[props.analysis.current_agent as AnalysisAgent] || '采购分析').replace(' Agent', ''))
const waitingRetry = computed(() => props.analysis.status === 'PENDING' && Boolean(props.analysis.retry_at))
const retrySeconds = computed(() => props.analysis.retry_at
  ? Math.max(0, Math.ceil((Date.parse(props.analysis.retry_at) - now.value) / 1000)) : 0)
const title = computed(() => waitingRetry.value ? `等待重试 · ${stage.value}`
  : props.analysis.status === 'PENDING' ? '等待后台调度' : `${stage.value}阶段`)
const elapsed = computed(() => Math.max(0, Math.floor((now.value - Date.parse(props.analysis.created_at)) / 1000)))
const progress = computed(() => props.analysis.live_progress?.agent === props.analysis.current_agent ? props.analysis.live_progress : undefined)
const lastCompleted = computed(() => {
  const name = [...analysisAgents].reverse().find(agent => props.analysis.outputs[agent])
  return name ? { label: analysisAgentLabels[name], summary: props.analysis.outputs[name]?.summary } : null
})
</script>

<template>
  <section
    class="analysis-activity"
    aria-label="当前分析阶段"
    aria-live="polite"
  >
    <div class="analysis-activity-heading">
      <LoaderCircle
        :size="18"
        class="spinning"
        aria-hidden="true"
      />
      <strong>{{ title }}</strong>
    </div>
    <p v-if="waitingRetry">
      <template v-if="analysis.error_code && analysisErrorLabels[analysis.error_code]">
        {{ analysisErrorLabels[analysis.error_code] }}。
      </template>
      {{ retrySeconds > 0 ? `约 ${retrySeconds} 秒后从未完成阶段继续。` : '后台正在调度，将从未完成阶段继续。' }}
    </p>
    <p v-else>
      {{ phaseLabels[progress?.phase || ''] || (analysis.status === 'PENDING' ? '任务已进入后台队列' : '正在准备本阶段分析') }}
    </p>
    <small>已完成 {{ Object.keys(analysis.outputs).length }} / 5 阶段 · 已用 {{ elapsed }} 秒 · {{ live ? '实时连接中' : '自动重连与刷新中' }}</small>
    <small v-if="analysis.recovery_attempts">
      自动重试 {{ analysis.recovery_attempts }} / {{ analysis.max_auto_retries }}
    </small>
    <progress
      :value="Object.keys(analysis.outputs).length"
      max="5"
      aria-label="已完成的分析阶段"
    />
    <div
      v-if="progress?.preview"
      class="analysis-stream-preview"
    >
      <small>当前结论预览 · 校验完成后写入正式报告</small>
      <p>{{ progress.preview }}</p>
    </div>
    <small v-else-if="progress?.phase === 'GENERATING'">
      等待可展示的结论片段，后台正在继续工作。
    </small>
    <small v-if="progress?.received_chars">本轮已接收 {{ progress.received_chars }} 个字符</small>
    <div
      v-if="!progress?.preview && lastCompleted"
      class="analysis-stream-preview"
    >
      <small>上一阶段已完成 · {{ lastCompleted.label }}</small>
      <p>{{ lastCompleted.summary }}</p>
    </div>
  </section>
</template>
