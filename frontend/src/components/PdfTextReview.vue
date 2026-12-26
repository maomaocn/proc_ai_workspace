<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue"
import { api, ApiError } from "../api/client"
import type { KnowledgeDocumentDetail, KnowledgePageText } from "../api/types"

const props = defineProps<{ document: KnowledgeDocumentDetail }>()
const emit = defineEmits<{ saved: []; preview: [page: number] }>()
const pageText = ref<KnowledgePageText | null>(null)
const text = ref("")
const busy = ref(false)
const error = ref("")
const notice = ref("")
let active = true

function pageList(key: string): number[] {
  const value = props.document.index_stats[key]
  return Array.isArray(value) ? value : []
}
const recovered = computed(() => pageList("ocr_pages"))
const reviewed = computed(() => pageList("reviewed_pages"))
const unreadable = computed(() => pageList("ocr_unreadable_pages").filter(page => !reviewed.value.includes(page)))
const pending = computed(() => recovered.value.filter(page => !reviewed.value.includes(page)))
interface RecoveryAttempt {
  page: number
  strategy: string
  result: string
  duration_ms?: number
  field?: string
  original_value?: string
  corrected_value?: string
  candidate_value?: string
  model_value?: string
  model?: string
  crop?: object
}
const attempts = computed(() => {
  const value = props.document.index_stats.ocr_trace
  return Array.isArray(value) ? value as RecoveryAttempt[] : []
})
const enhancedText = computed(() => attempts.value.some(attempt =>
  attempt.page === pageText.value?.page_number && attempt.result === "FIELD_RECOVERED",
))
const manualReviewPages = computed(() => [...new Set(attempts.value
  .filter(row => ["FIELD_CONFLICT", "MODEL_UNCERTAIN", "MODEL_UNAVAILABLE"].includes(row.result))
  .map(row => row.page))].filter(page => !reviewed.value.includes(page)))
const evidence = ref<{ index: number; url: string } | null>(null)
const evidenceError = ref("")
const evidenceLoading = ref<number | null>(null)
let evidenceRequest: AbortController | null = null
const strategyLabels: Record<string, string> = {
  RENDER: "渲染原页", PADDLEOCR: "PaddleOCR 整页识别",
  TESSERACT_PSM_3: "Tesseract 自动分段", TESSERACT_PSM_6: "Tesseract 整块识别",
  TESSERACT_PSM_1: "Tesseract 方向检测",
  TESSERACT_CONTRAST: "Tesseract 增强对比识别", TESSERACT_SPARSE: "Tesseract 高分辨率稀疏识别",
  TESSERACT_FIELD_LINE: "Tesseract 局部单行复识别", TESSERACT_FIELD_CONTRAST: "Tesseract 局部增强对比复识别",
  OLLAMA_FIELD_REVIEW: "原图模型复核",
  PAGE_DEADLINE: "单页识别时限",
}
const resultLabels: Record<string, string> = {
  ENGINE_UNAVAILABLE: "识别引擎不可用",
  RECOVERED: "已提取", NO_TEXT: "未提取到文字", TimeoutExpired: "超时",
  CalledProcessError: "工具退出失败", InterruptedError: "任务取消",
  SUSPECT_FIELD: "发现可疑字段", FIELD_RECOVERED: "已复识别",
  FIELD_UNRESOLVED: "字段待核对", FIELD_CONFLICT: "识别值冲突，待核对", FIELD_UNLOCATED: "无法定位字段，待核对",
  FIELD_RECHECKED: "已读取原图局部",
  MODEL_UNCERTAIN: "复核依据不足，请人工确认", MODEL_UNAVAILABLE: "模型复核未完成，请人工确认",
}
const page = ref(pending.value[0] ?? unreadable.value[0] ?? 1)
const maxPage = computed(() => Number(props.document.index_stats.physical_pages) || undefined)
const canRead = computed(() => ["READY", "FAILED"].includes(props.document.status))
const canEdit = computed(() => !props.document.collection_locked
  && ["WRITE", "ADMIN"].includes(props.document.effective_permission ?? "READ"))

watch(() => [props.document.id, props.document.index_version], () => {
  pageText.value = null
  closeEvidence()
})
watch(page, () => { pageText.value = null; error.value = ""; notice.value = "" })
onBeforeUnmount(() => {
  active = false
  closeEvidence()
})

function closeEvidence() {
  evidenceRequest?.abort()
  evidenceRequest = null
  if (evidence.value) URL.revokeObjectURL(evidence.value.url)
  evidence.value = null
  evidenceError.value = ""
  evidenceLoading.value = null
}

async function toggleEvidence(index: number) {
  const wasOpen = evidence.value?.index === index
  closeEvidence()
  if (wasOpen) return
  const request = new AbortController()
  evidenceRequest = request
  evidenceLoading.value = index
  try {
    const image = await api.knowledgeOcrEvidence(
      props.document.id, index, props.document.index_version, request.signal,
    )
    if (!request.signal.aborted) evidence.value = { index, url: URL.createObjectURL(image) }
  } catch (value) {
    if (!request.signal.aborted) {
      evidenceError.value = value instanceof ApiError ? value.message : "原图局部读取失败"
    }
  } finally {
    if (evidenceRequest === request) {
      evidenceRequest = null
      evidenceLoading.value = null
    }
  }
}

async function loadPage() {
  if (busy.value || !Number.isInteger(page.value) || page.value < 1) return
  busy.value = true
  error.value = ""
  notice.value = ""
  pageText.value = null
  try {
    const result = await api.knowledgePageText(props.document.id, page.value)
    if (!active) return
    pageText.value = result
    text.value = result.reviewed_text ?? result.original_text
  } catch (value) {
    error.value = value instanceof ApiError ? value.message : "读取页面文本失败"
  } finally {
    busy.value = false
  }
}

async function save() {
  const current = pageText.value
  if (!current || !text.value.trim() || !canEdit.value || busy.value) return
  busy.value = true
  error.value = ""
  try {
    await api.saveKnowledgePageText(props.document.id, current.page_number, current.index_version, text.value)
    if (!active) return
    pageText.value = null
    notice.value = "已保存校准。重建索引时将直接使用该页的确认文本。"
    emit("saved")
  } catch (value) {
    error.value = value instanceof ApiError ? value.message : "保存校准失败"
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section
    class="chunk-section"
    aria-label="PDF 识别与校准"
  >
    <div class="panel-heading">
      <h2>PDF 识别与校准</h2>
    </div>
    <p v-if="!canRead">
      正在提取文字。缺少文字的页面会自动尝试本地 OCR。
    </p>
    <p
      v-if="pending.length"
      class="upload-hint"
    >
      待校准的 OCR 页：{{ pending.join("、") }}。识别文本可检索，核对保存后该页字段才能参与供应商筛选。
    </p>
    <p
      v-if="reviewed.length"
      class="upload-hint"
    >
      第 {{ reviewed.join("、") }} 页已确认。重建索引使用确认文本并跳过这些页的 OCR。
    </p>
    <p
      v-if="unreadable.length"
      class="inline-error"
      role="status"
    >
      第 {{ unreadable.join("、") }} 页未能恢复文字。可对照 PDF 手工录入该页。
    </p>
    <p
      v-if="manualReviewPages.length"
      class="inline-error"
      role="status"
    >
      第 {{ manualReviewPages.join("、") }} 页有报价字段需要人工确认。可在「查看识别过程」中对照复核值和原图。
    </p>
    <p
      v-if="document.index_stats.ocr_attempts"
      class="upload-hint"
    >
      {{ document.index_stats.parse_cache_hit ? "已复用的 OCR 记录" : "后台 OCR" }}累计尝试 {{ document.index_stats.ocr_attempts }} 次。
    </p>
    <details v-if="attempts.length">
      <summary>查看识别过程</summary>
      <ul>
        <li
          v-for="(attempt, index) in attempts"
          :key="index"
        >
          第 {{ attempt.page }} 页 · {{ strategyLabels[attempt.strategy] || attempt.strategy }}
          · {{ resultLabels[attempt.result] || attempt.result }}
          <span v-if="attempt.model">
            · {{ attempt.field }}，初次 OCR「{{ attempt.original_value }}」，
            局部 OCR「{{ attempt.candidate_value ?? '无法确认' }}」，
            {{ attempt.model }}「{{ attempt.model_value ?? '无法确认' }}」
            <template v-if="attempt.corrected_value">，采用「{{ attempt.corrected_value }}」</template>
          </span>
          <span v-else-if="attempt.field">
            · {{ attempt.field }}「{{ attempt.original_value }}」{{ attempt.corrected_value ? ` → 「${attempt.corrected_value}」` : '' }}{{ attempt.candidate_value ? `，候选值「${attempt.candidate_value}」` : '' }}
          </span>
          <span v-if="attempt.duration_ms !== undefined">（{{ attempt.duration_ms }} 毫秒）</span>
          <template v-if="attempt.crop">
            <button
              type="button"
              class="text-button ocr-evidence-action"
              :aria-expanded="evidence?.index === index"
              :disabled="evidenceLoading === index"
              @click="toggleEvidence(index)"
            >
              {{ evidenceLoading === index ? "读取原图局部中" : evidence?.index === index ? "收起原图局部" : "查看原图局部" }}
            </button>
            <button
              type="button"
              class="text-button ocr-evidence-action"
              @click="emit('preview', attempt.page)"
            >
              定位原页
            </button>
            <figure
              v-if="evidence?.index === index"
              class="ocr-evidence"
            >
              <img
                :src="evidence.url"
                :alt="`第 ${attempt.page} 页原图局部 · ${attempt.field}`"
              >
            </figure>
          </template>
        </li>
      </ul>
      <p
        v-if="evidenceError"
        class="inline-error"
        role="alert"
      >
        {{ evidenceError }}
      </p>
    </details>
    <p
      v-if="document.index_stats.ocr_status === 'UNAVAILABLE'"
      class="inline-error"
      role="status"
    >
      当前服务无法调用本地 OCR 工具。仍可对照原始 PDF 手工校准。
    </p>
    <form
      class="pdf-review-controls"
      @submit.prevent="loadPage"
    >
      <label>原始页码 <input
        v-model.number="page"
        type="number"
        min="1"
        :max="maxPage"
        required
        :disabled="busy || !canRead"
      ></label>
      <button
        type="submit"
        class="secondary-button"
        :disabled="busy || !canRead"
      >
        读取页面文本
      </button>
      <button
        v-if="pageText"
        type="button"
        class="text-button"
        @click="emit('preview', pageText.page_number)"
      >
        定位原始 PDF
      </button>
    </form>
    <p
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p>
    <p
      v-if="notice"
      role="status"
    >
      {{ notice }}
    </p>
    <form
      v-if="pageText"
      @submit.prevent="save"
    >
      <div class="pdf-review-texts">
        <div>
          <h3>{{ enhancedText ? "增强复识别文本" : pageText.source === "OCR" ? "原 OCR 文本" : "原提取文本" }}</h3>
          <pre>{{ pageText.original_text || "该页未提取到文字。" }}</pre>
        </div>
        <label>
          校准文本
          <textarea
            v-model="text"
            rows="10"
            maxlength="60000"
            :readonly="!canEdit"
            :disabled="busy"
          />
        </label>
      </div>
      <template v-if="canEdit">
        <p class="upload-hint">
          请按原页核对公司、品类、币种与单价、可供数量、工作日交期和经营状态。保留字段名称及原有分行。
        </p>
        <button
          type="submit"
          class="secondary-button"
          :disabled="busy || !text.trim()"
        >
          确认该页并重建索引
        </button>
      </template>
      <p v-if="pageText.reviewed_at">
        上次校准时间 {{ new Date(pageText.reviewed_at).toLocaleString() }}
      </p>
    </form>
  </section>
</template>

<style scoped>
.ocr-evidence {
  margin: 0.5rem 0 0;
}

.ocr-evidence-action {
  margin-inline-start: 0.5rem;
}

.ocr-evidence img {
  display: block;
  max-width: 100%;
  height: auto;
}
</style>

<style scoped>
.pdf-review-controls { display: flex; gap: .75rem; align-items: center; flex-wrap: wrap; }
.pdf-review-controls input { width: 5rem; }
.pdf-review-texts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem; margin-block: 1rem; }
.pdf-review-texts pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 20rem; overflow: auto; }
.pdf-review-texts textarea { display: block; width: 100%; resize: vertical; }
@media (max-width: 720px) { .pdf-review-texts { grid-template-columns: 1fr; } }
</style>
