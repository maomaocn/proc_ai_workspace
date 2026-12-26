<script setup lang="ts">
import { Download, ExternalLink, FileSearch, RefreshCw } from "@lucide/vue"
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue"
import { api, ApiError } from "../api/client"
import type { KnowledgeDocumentDetail } from "../api/types"
import { locateTextChunk } from "../sourceLocation"

const props = defineProps<{
  document: KnowledgeDocumentDetail; chunkId?: string; page?: string; excerpt?: { start: number; end: number }
}>()
const root = ref<HTMLElement | null>(null)
const loading = ref(true)
const error = ref("")
const sourceUrl = ref("")
const text = ref("")
let disposed = false
let controller: AbortController | null = null
const target = computed(() => props.document.chunks.find(chunk => chunk.id === props.chunkId))
const isPdf = computed(() => props.document.mime_type === "application/pdf")
const pageCount = computed(() => Number(props.document.index_stats.physical_pages) || props.document.chunks.reduce((max, chunk) => Math.max(max, chunk.page_number || 1), 1))
const requestedPage = computed(() => props.page && /^[1-9]\d{0,5}$/.test(props.page) ? Number(props.page) : null)
const stale = computed(() => Boolean(props.chunkId && !target.value))
const invalidPage = computed(() => !props.chunkId && props.page !== undefined && (!requestedPage.value || requestedPage.value > pageCount.value))
const missingPage = computed(() => isPdf.value && target.value && !target.value.page_number)
const locationError = computed(() => stale.value || invalidPage.value || missingPage.value)
const currentPage = computed(() => target.value?.page_number || requestedPage.value || 1)
const pdfUrl = computed(() => sourceUrl.value ? `${sourceUrl.value}#page=${currentPage.value}&view=FitH` : "")
const range = computed(() => target.value && !isPdf.value
  ? locateTextChunk(text.value, props.document.chunks, target.value.id, props.excerpt)
  : null)
const context = computed(() => {
  const match = range.value
  if (!match) return { before: text.value.slice(0, 6000), matched: "", after: "", line: 1, clipped: text.value.length > 6000 }
  const start = Math.max(0, match.start - 1200), end = Math.min(text.value.length, match.end + 1200)
  return { before: text.value.slice(start, match.start), matched: text.value.slice(match.start, match.end),
    after: text.value.slice(match.end, end), line: text.value.slice(0, match.start).split(/\r\n|\n|\r/).length,
    clipped: start > 0 || end < text.value.length }
})
async function scrollToReference() {
  if (!props.chunkId && !props.page) return
  await nextTick()
  if (disposed) return
  const element = (!isPdf.value && root.value?.querySelector(".original-text mark")) || root.value
  element?.scrollIntoView?.({ block: isPdf.value ? "start" : "center", behavior: "instant" })
}
async function load() {
  controller?.abort()
  controller = new AbortController()
  const request = controller
  loading.value = true; error.value = ""
  if (sourceUrl.value) URL.revokeObjectURL(sourceUrl.value)
  sourceUrl.value = ""; text.value = ""
  try {
    const blob = await api.knowledgeSourceFile(props.document.id, request.signal)
    const content = isPdf.value ? "" : await blob.text()
    if (disposed || request !== controller || request.signal.aborted) return
    sourceUrl.value = URL.createObjectURL(blob)
    text.value = content
  } catch (caught) {
    if (!disposed && !request.signal.aborted) error.value = caught instanceof ApiError ? caught.message : "原始文件读取失败，可重试或查看下方索引片段"
  } finally {
    if (!disposed && request === controller) { loading.value = false; void scrollToReference() }
  }
}
watch(() => [props.chunkId, props.page, props.excerpt], scrollToReference)
onMounted(load)
onUnmounted(() => { disposed = true; controller?.abort(); if (sourceUrl.value) URL.revokeObjectURL(sourceUrl.value) })
</script>

<template>
  <section
    ref="root"
    class="original-document"
    aria-label="原始文件定位"
    :aria-busy="loading"
  >
    <div class="original-heading">
      <div>
        <p class="section-label">
          ORIGINAL SOURCE
        </p>
        <h2><FileSearch :size="20" />原始文件</h2>
      </div>
      <div
        v-if="sourceUrl"
        class="original-actions"
      >
        <a
          v-if="isPdf"
          :href="locationError ? sourceUrl : pdfUrl"
          target="_blank"
          rel="noopener noreferrer"
        ><ExternalLink :size="15" />在新窗口查看PDF</a>
        <a
          :href="sourceUrl"
          :download="document.filename"
        ><Download :size="15" />下载原文件</a>
      </div>
    </div>
    <p
      v-if="locationError"
      class="inline-error"
      role="alert"
    >
      {{ stale ? '该引用片段已失效，文档可能已重建索引。请重新检索获取最新引用。' : missingPage ? '该片段缺少原始页码，无法精确定位。可在新窗口查看文件全文并核对。' : '引用页码无效，请重新检索获取有效位置。' }}
    </p>
    <p
      v-else-if="target && !loading && !error"
      class="source-location-notice"
      role="status"
    >
      {{ isPdf ? `已定位原始PDF第 ${currentPage} 页` : range ? `已定位原始文本第 ${context.line} 行` : '引用原文待核对' }} · 片段 #{{ target.chunk_index + 1 }}
    </p>
    <p
      v-if="loading"
      role="status"
    >
      正在加载原始文件…
    </p>
    <div
      v-else-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
      <button
        type="button"
        class="text-button"
        @click="load"
      >
        <RefreshCw :size="14" />重试
      </button>
    </div>
    <div
      v-else-if="!locationError && sourceUrl"
      :class="['original-content', { 'with-reference': isPdf && target }]"
    >
      <div v-if="isPdf">
        <iframe
          :key="pdfUrl"
          class="original-pdf"
          :src="pdfUrl"
          :title="`${document.filename} · 第 ${currentPage} 页`"
        />
        <p class="source-preview-note">
          预览使用原始PDF。若浏览器未显示对应页，可在新窗口打开或使用PDF工具栏输入页码。
        </p>
      </div>
      <div
        v-else
        class="original-text-panel"
      >
        <p
          v-if="target && !range"
          class="inline-error"
          role="alert"
        >
          原文与索引片段未能精确匹配，未高亮猜测位置。可下载原文件核对或重新检索。
        </p>
        <p class="source-preview-note">
          {{ range ? `原文第 ${context.line} 行附近 · 黄色为命中内容` : '原始文本预览' }}{{ context.clipped ? ' · 已截取附近上下文，全文可下载查看' : '' }}
        </p>
        <pre class="original-text"><span>{{ context.before }}</span><mark v-if="context.matched">{{ context.matched }}</mark><span>{{ context.after }}</span></pre>
      </div>
      <aside
        v-if="isPdf && target"
        class="original-match"
        aria-label="命中的索引片段"
      >
        <h3>命中片段 · 第 {{ target.page_number }} 页</h3>
        <p>在左侧原始PDF对应页核对以下文本。</p>
        <blockquote>{{ excerpt ? target.content.slice(excerpt.start, excerpt.end) : target.content }}</blockquote>
      </aside>
    </div>
  </section>
</template>
