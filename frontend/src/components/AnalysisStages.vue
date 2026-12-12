<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue"
import { analysisAgents, analysisAgentLabels, analysisErrorLabels, type ProcurementAnalysis } from "../api/types"
import AnalysisActivity from "./AnalysisActivity.vue"

defineProps<{ analysis: ProcurementAnalysis; live: boolean }>()
const now = ref(Date.now())
let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => { timer = setInterval(() => { now.value = Date.now() }, 1000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <section
    class="analysis-stages"
    aria-label="采购分析进度"
    aria-live="polite"
  >
    <div class="panel-heading">
      <div><h2>采购分析 · 第 {{ analysis.report_version }} 版</h2><p>已完成 {{ Object.keys(analysis.outputs).length }} / 5 个阶段 · 已用 {{ Math.max(0, Math.floor(((analysis.finished_at ? Date.parse(analysis.finished_at) : now) - Date.parse(analysis.created_at)) / 1000)) }} 秒</p></div>
      <span>{{ analysis.status === 'READY' ? '报告已就绪' : analysis.status === 'FAILED' ? '分析失败' : analysis.retry_at ? '等待自动重试' : live ? '进度实时更新中' : '连接中，自动刷新已开启' }}</span>
    </div>
    <ol class="analysis-stage-list">
      <li
        v-for="name in analysisAgents"
        :key="name"
        :class="{ done: analysis.outputs[name], active: analysis.current_agent === name && (analysis.status === 'RUNNING' || analysis.retry_at) }"
      >
        <span>{{ analysisAgentLabels[name] }}</span>
        <strong>{{ analysis.outputs[name] ? '已完成' : analysis.current_agent === name ? analysis.status === 'FAILED' ? '失败' : analysis.retry_at ? '等待重试' : '处理中' : '等待上游结果' }}</strong>
      </li>
    </ol>
    <AnalysisActivity
      v-if="analysis.status === 'PENDING' || analysis.status === 'RUNNING'"
      :analysis="analysis"
      :live="live"
    />
    <p v-if="analysis.status === 'PENDING' || analysis.status === 'RUNNING'">
      可以离开页面，后台分析会继续执行。报告完成后核对内容，再提交审批。
    </p>
    <p v-if="analysis.status === 'READY' && analysis.recovery_attempts">
      已通过 {{ analysis.recovery_attempts }} 次自动重试完成分析。
    </p>
    <div
      v-if="analysis.status === 'FAILED'"
      class="inline-error analysis-failure"
    >
      <div role="alert">
        <strong>{{ analysisErrorLabels[analysis.error_code || ''] || '采购分析未能完成' }}</strong>
        <p>
          自动重试 {{ analysis.recovery_attempts ?? 0 }} / {{ analysis.max_auto_retries ?? 3 }}。
          <template v-if="!analysis.recovery_attempts">
            本次失败未安排自动重试。
          </template>
          <template v-else-if="analysis.recovery_attempts === analysis.max_auto_retries">
            已达到自动重试上限。
          </template>
        </p>
        <small v-if="analysis.error_code">错误代码 {{ analysis.error_code }}</small>
      </div>
      <slot name="failure-action" />
    </div>
  </section>
</template>
