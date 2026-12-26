<script setup lang="ts">
import { displayStatus } from "../ui/labels"
import { ArrowLeft, FileText, RefreshCw } from "@lucide/vue"
import { computed, onMounted, onUnmounted, ref, watch } from "vue"
import { useRoute } from "vue-router"

import { ApiError, api } from "../api/client"
import type { IndexSettings, KnowledgeDocumentDetail } from "../api/types"
import { auth } from "../auth/store"
import SplitSettings from "../components/SplitSettings.vue"
import KnowledgeProgress from "../components/KnowledgeProgress.vue"
import OriginalDocument from "../components/OriginalDocument.vue"
import PdfTextReview from "../components/PdfTextReview.vue"
import SupplierExtractionPanel from '../components/SupplierExtractionPanel.vue'
import { useKnowledgeProgress } from "../composables/useKnowledgeProgress"
import { splitLabel, stageLabel } from "../knowledge"

const route = useRoute()
const referenceChunk = computed(() => typeof route.query?.chunk === 'string' ? route.query.chunk : undefined)
const referencePage = computed(() => typeof route.query?.page === 'string' ? route.query.page : undefined)
const referenceExcerpt = computed(() => {
  const { excerptStart, excerptEnd } = route.query
  if (typeof excerptStart === 'string' && typeof excerptEnd === 'string'
      && /^\d{1,5}$/.test(excerptStart) && /^\d{1,5}$/.test(excerptEnd)) {
    return { start: Number(excerptStart), end: Number(excerptEnd) }
  }
  return undefined
})
const calibrationPage = ref<number | null>(null)
const referenceSupplier = computed(() => typeof route.query?.supplier === 'string' ? route.query.supplier : undefined)
const referenceSupplierChunk = computed(() => typeof route.query?.supplierChunk === 'string' ? route.query.supplierChunk : undefined)
const documentPanels = computed(() => referenceSupplier.value ? ['suppliers', 'original'] : ['original', 'suppliers'])
const document = ref<KnowledgeDocumentDetail | null>(null)
const loading = ref(true)
const reindexing = ref(false)
const error = ref("")
const indexSettings = ref<IndexSettings>({ split_mode: "recursive", chunk_size: 700, chunk_overlap: 100, semantic_threshold: 0.65 })
let initialized = false
let disposed = false
let timer: ReturnType<typeof setTimeout> | undefined
const processing = computed(() => document.value && ["PENDING", "INDEXING"].includes(document.value.status))
const duplicateText = computed(() => document.value?.error_code === "DOCUMENT_DUPLICATE_TEXT")
const duplicateDocumentId = computed(() => {
  const id = document.value?.index_stats.duplicate_document_id
  return typeof id === "string" ? id : undefined
})
const isAdmin = computed(() => !document.value?.collection_locked &&
  (document.value?.effective_permission === 'ADMIN' || (!document.value?.effective_permission && auth.user.value?.roles.includes("ADMIN"))))

const progress = useKnowledgeProgress(snapshot => {
  if (!document.value || disposed) return
  const update = snapshot.documents.find(doc => doc.id === document.value?.id)
  if (!update || update.index_version < document.value.index_version ||
    (update.index_version === document.value.index_version && Date.parse(update.updated_at) < Date.parse(document.value.updated_at))) return
  const wasProcessing = processing.value
  document.value = { ...document.value, ...update, chunk_count: Number(update.index_stats.chunk_count ?? document.value.chunk_count) }
  scheduleRefresh()
  if (wasProcessing && !processing.value) void loadDocument(true)
})

function scheduleRefresh(): void {
  clearTimeout(timer)
  if (disposed) return
  if (progress.state.value === "denied") {
    document.value = null
    error.value = "知识库访问权限已失效，请重新登录。"
    return
  }
  if (!document.value || !processing.value) { progress.stop(); return }
  progress.start(document.value.collection_id, document.value.id)
  if (progress.state.value !== "live") timer = setTimeout(() => { void loadDocument(true) }, 1500)
}
watch(progress.state, scheduleRefresh)

function formatBytes(bytes: number): string {
  return bytes < 1024 * 1024
    ? `${(bytes / 1024).toFixed(1)} KB`
    : `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

async function loadDocument(quiet = false): Promise<void> {
  if (!quiet) loading.value = true
  error.value = ""
  const documentId = String(route.params.documentId)
  try {
    const result = await api.knowledgeDocument(documentId)
    if (disposed || documentId !== String(route.params.documentId)) return
    document.value = result
    if (!initialized) { indexSettings.value = { ...result.index_settings }; initialized = true }
    scheduleRefresh()
  } catch (value) {
    if (disposed || documentId !== String(route.params.documentId)) return
    const denied = value instanceof ApiError && [401, 403, 404].includes(value.status)
    if (denied) { document.value = null; progress.stop(); clearTimeout(timer) }
    error.value = value instanceof ApiError ? value.message : "文档读取失败"
    if (!denied && quiet) timer = setTimeout(() => { void loadDocument(true) }, 4000)
  } finally {
    loading.value = false
  }
}

async function reindex(): Promise<void> {
  if (!document.value) return
  reindexing.value = true
  error.value = ""
  try {
    await api.reindexKnowledgeDocument(document.value.id, indexSettings.value)
    await loadDocument()
  } catch (value) {
    error.value = value instanceof ApiError ? value.message : "重建索引失败"
  } finally {
    reindexing.value = false
  }
}

onMounted(() => { void loadDocument() })
watch(() => route.params.documentId, () => {
  progress.stop()
  clearTimeout(timer)
  initialized = false
  calibrationPage.value = null
  document.value = null
  void loadDocument()
})
onUnmounted(() => { disposed = true; clearTimeout(timer) })
</script>

<template>
  <div class="document-detail-page">
    <RouterLink
      class="back-link"
      to="/knowledge"
    >
      <ArrowLeft :size="17" />
      返回知识库
    </RouterLink>

    <p
      v-if="loading"
      class="knowledge-state"
    >
      正在读取文档…
    </p>
    <div
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </div>
    <template v-if="document">
      <header class="document-detail-header">
        <div class="document-detail-icon">
          <FileText :size="24" />
        </div>
        <div>
          <p class="section-label">
            KNOWLEDGE DOCUMENT
          </p>
          <h1>{{ document.filename }}</h1>
          <p>
            {{ formatBytes(document.size_bytes) }} · {{ document.mime_type }} · 索引版本
            {{ document.index_version }}
          </p>
          <a
            v-if="document.status === 'READY'"
            href="#supplier-dossier-status"
          >查看供应商档案状态</a>
        </div>
        <span :class="['document-status', document.requires_reindex ? 'pending' : document.status.toLowerCase()]">
          {{ duplicateText ? '正文重复' : document.requires_reindex ? '待重建索引' : displayStatus(document.status) }}
        </span>
      </header>
      <p v-if="duplicateText" class="progress-connection" role="status">
        此 PDF 的正文与同一知识库已有文档一致，已跳过索引。
        <RouterLink
          v-if="duplicateDocumentId"
          :to="{ name: 'knowledge-document', params: { documentId: duplicateDocumentId } }"
        >查看已入库文档 {{ document.index_stats.duplicate_filename }}</RouterLink>
      </p>

      <template
        v-for="panel in documentPanels"
        :key="panel"
      >
        <OriginalDocument
          v-if="panel === 'original'"
          :key="`${document.id}-${document.index_version}`"
          :document="document"
          :chunk-id="calibrationPage === null ? referenceChunk : undefined"
          :excerpt="calibrationPage === null ? referenceExcerpt : undefined"
          :page="calibrationPage === null ? referencePage : String(calibrationPage)"
        />
        <SupplierExtractionPanel
          v-else-if="document.status === 'READY'"
          :key="`${document.id}-${document.index_version}-suppliers`"
          :document-id="document.id"
          :collection-id="document.collection_id"
          :can-manage-access="Boolean(isAdmin)"
          :supplier="referenceSupplier"
          :supplier-chunk="referenceSupplierChunk"
        />
      </template>

      <PdfTextReview
        v-if="document.mime_type === 'application/pdf'"
        :key="document.id"
        :document="document"
        @preview="page => calibrationPage = page"
        @saved="loadDocument(true)"
      />

      <section class="document-metadata">
        <div><span>上传者</span><strong>{{ document.uploader.username }}</strong></div>
        <div><span>分块数量</span><strong>{{ document.chunk_count }}</strong></div>
        <div><span>SHA-256</span><code>{{ document.sha256 }}</code></div>
        <div><span>最近更新</span><strong>{{ new Date(document.updated_at).toLocaleString() }}</strong></div>
      </section>

      <section class="document-metadata">
        <div><span>当前切分方式</span><strong>{{ splitLabel(document.index_settings.split_mode) }}</strong></div>
        <div><span>片段长度 / 重叠</span><strong>{{ document.index_settings.chunk_size }} / {{ document.index_settings.chunk_overlap }} 字符</strong></div>
        <div><span>索引模型</span><code>{{ document.embedding_profile || "旧版索引，建议使用本地模型重建" }}</code></div>
        <div><span>处理阶段</span><strong>{{ stageLabel(document.index_stage) }} · {{ document.index_progress }}%</strong></div>
      </section>
      <p
        v-if="document.requires_reindex"
        class="inline-error"
        role="status"
      >
        当前向量模型与此文档索引不一致。重建索引后，该文档才能参与当前模型的检索。
      </p>
      <KnowledgeProgress
        v-if="processing"
        :document="document"
      />
      <p
        v-if="processing"
        class="progress-connection"
        role="status"
      >
        {{ progress.state.value === 'live' ? '进度实时更新中，可以离开此页，后台任务会继续执行。' : '实时进度连接中，自动刷新已开启。' }}
      </p>
      <p
        v-if="document.error_code && !duplicateText"
        class="inline-error"
        role="alert"
      >
        {{ document.error_code === 'DOCUMENT_EMPTY' && document.mime_type === 'application/pdf'
          ? '未取得可索引文字。可在「PDF 识别与校准」对照原始页补录。'
          : document.error_code + '。请检查文档与模型服务后重建索引。' }}
      </p>
      <section
        v-if="Object.keys(document.index_stats).length"
        class="document-metadata"
      >
        <div
          v-for="key in ['parse_s', 'split_s', 'embedding_s', 'write_s', 'total_s']"
          :key="key"
        >
          <span>{{ ({ parse_s: '解析耗时', split_s: '切分耗时', embedding_s: '向量化耗时', write_s: '写库耗时', total_s: '总耗时' } as Record<string, string>)[key] }}</span><strong>{{ document.index_stats[key] ?? '—' }} 秒</strong>
        </div>
        <div><span>新计算 / 复用文本数</span><strong>{{ document.index_stats.embedded_texts ?? 0 }} / {{ document.index_stats.reused_texts ?? 0 }}</strong></div>
        <div><span>PDF 解析进程 / 解析缓存命中</span><strong>{{ document.index_stats.pdf_workers ?? 0 }} / {{ document.index_stats.parse_cache_hit ? '是' : '否' }}</strong></div>
      </section>
      <form
        v-if="isAdmin"
        class="batch-upload"
        @submit.prevent="reindex"
      >
        <SplitSettings
          v-model="indexSettings"
          :disabled="Boolean(processing) || reindexing"
        />
        <button
          class="secondary-button"
          type="submit"
          :disabled="Boolean(processing) || reindexing"
        >
          <RefreshCw :size="17" />{{ reindexing ? '提交中…' : '按此配置重建索引' }}
        </button>
        <p class="upload-hint">
          上方显示本次索引使用的配置；更改表单后，提交重建才会应用。重建期间该文档暂不可检索。
        </p>
      </form>

      <section class="chunk-section">
        <div class="panel-heading">
          <div>
            <p class="section-label">
              INDEXED CHUNKS
            </p>
            <h2>可见片段</h2>
          </div>
          <span>{{ document.chunks.length }} 个</span>
        </div>
        <p
          v-if="document.chunks.length === 0"
          class="panel-placeholder"
        >
          暂无已索引片段。
        </p>
        <article
          v-for="chunk in document.chunks"
          :id="`chunk-${chunk.id}`"
          :key="chunk.id"
          class="chunk-row"
          :class="{ 'referenced-chunk': chunk.id === referenceChunk }"
        >
          <div>
            <span>#{{ chunk.chunk_index + 1 }}</span>
            <span>{{ chunk.page_number ? `第 ${chunk.page_number} 页` : "页码不可用" }}</span>
          </div>
          <p>
            <mark v-if="chunk.id === referenceChunk">{{ referenceExcerpt ? chunk.content.slice(referenceExcerpt.start, referenceExcerpt.end) : chunk.content }}</mark><template v-else>
              {{ chunk.content }}
            </template>
          </p>
        </article>
      </section>
    </template>
  </div>
</template>
