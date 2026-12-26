<script setup lang="ts">
import {
  BookOpenCheck,
  ChevronDown,
  FileSearch,
  FileText,
  RefreshCw,
  Search,
  Trash2,
  Upload,
} from "@lucide/vue"
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue"

import { ApiError, api } from "../api/client"
import { auth } from "../auth/store"
import type {
  KnowledgeCollection,
  KnowledgeConfiguration,
  IndexSettings,
  BatchUploadResponse,
  KnowledgeDocument,
  KnowledgeProgressSnapshot,
  KnowledgeSearchResponse,
} from "../api/types"
import ConfirmDialog from "../components/ConfirmDialog.vue"
import SourceCitation from "../components/SourceCitation.vue"
import SplitSettings from "../components/SplitSettings.vue"
import { splitLabel } from "../knowledge"
import KnowledgeProgress from "../components/KnowledgeProgress.vue"
import KnowledgeLibraryPanel from "../components/KnowledgeLibraryPanel.vue"
import KnowledgeChangeDialog from "../components/KnowledgeChangeDialog.vue"
import DocumentGuide from "../components/DocumentGuide.vue"
import { useKnowledgeProgress } from "../composables/useKnowledgeProgress"

const collections = ref<KnowledgeCollection[]>([])
const selectedCollectionId = ref("")
const documents = ref<KnowledgeDocument[]>([])
const selectedFiles = ref<File[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const configuration = ref<KnowledgeConfiguration | null>(null)
const splitSettings = ref<IndexSettings>({ split_mode: "recursive", chunk_size: 700, chunk_overlap: 100, semantic_threshold: 0.65 })
const uploadResults = ref<BatchUploadResponse | null>(null)
let pollTimer: ReturnType<typeof setTimeout> | undefined
let disposed = false
const query = ref("")
const topK = ref(5)
const result = ref<KnowledgeSearchResponse | null>(null)
const loading = ref(true)
const documentsLoading = ref(false)
const uploading = ref(false)
const searching = ref(false)
const deleting = ref(false)
const error = ref("")
const notice = ref("")
const pendingDelete = ref<KnowledgeDocument | null>(null)
const expandedDocumentId = ref("")
const openedLibrary = ref<HTMLElement | null>(null)
const queryInput = ref<HTMLTextAreaElement | null>(null)
const topicNotice = ref("")
let searchRevision = 0

const progress = useKnowledgeProgress(applyProgress)
const hasProcessing = computed(() => documents.value.some(doc => ["PENDING", "INDEXING"].includes(doc.status)))

function applyProgress(snapshot: KnowledgeProgressSnapshot): void {
  if (disposed || snapshot.collection_id !== selectedCollectionId.value) return
  const updates = new Map(snapshot.documents.map(doc => [doc.id, doc]))
  const currentIds = new Set(documents.value.map(doc => doc.id))
  let reload = snapshot.documents.some(doc => !currentIds.has(doc.id))
  documents.value = documents.value.filter(doc => updates.has(doc.id)).map(doc => {
    const update = updates.get(doc.id)!
    if (update.index_version < doc.index_version || (update.index_version === doc.index_version && Date.parse(update.updated_at) < Date.parse(doc.updated_at))) return doc
    if (["PENDING", "INDEXING"].includes(doc.status) && !["PENDING", "INDEXING"].includes(update.status)) reload = true
    return { ...doc, ...update, chunk_count: Number(update.index_stats.chunk_count ?? doc.chunk_count) }
  })
  scheduleRefresh()
  if (reload) void loadDocuments(true)
}

const selectedCollection = computed(() =>
  collections.value.find((collection) => collection.id === selectedCollectionId.value),
)

const documentChangeTarget = ref<{ id: string; name: string; action: 'DELETE_DOCUMENT'; documentId: string; documentName: string } | null>(null)
const collectionLocked = computed(() => Boolean(selectedCollection.value?.pending_change_action) || selectedCollection.value?.publication_status === 'PENDING' || selectedCollection.value?.visibility === 'PUBLIC')
const canWrite = computed(() => Boolean(selectedCollection.value && selectedCollection.value.effective_permission !== 'READ' && !collectionLocked.value))
const canManage = computed(() => selectedCollection.value?.effective_permission === 'ADMIN' && !collectionLocked.value)
const canRequestDocumentDelete = computed(() => selectedCollection.value?.created_by === auth.user.value?.id && !selectedCollection.value?.pending_change_action && selectedCollection.value?.publication_status !== 'PENDING')

function requestDocumentDelete(document: KnowledgeDocument) {
  const collection = selectedCollection.value
  if (!collection) return
  if (collection.ever_public || collection.visibility === 'PUBLIC') {
    documentChangeTarget.value = { id: collection.id, name: collection.name, action: 'DELETE_DOCUMENT', documentId: document.id, documentName: document.filename }
  } else pendingDelete.value = document
}
async function documentChangeSaved(message: string) { notice.value = message; await refreshAll() }

function errorMessage(value: unknown): string {
  return value instanceof ApiError ? value.message : "请求失败，请稍后重试"
}

function statusLabel(status: KnowledgeDocument["status"]): string {
  return {
    PENDING: "等待索引",
    INDEXING: "索引中",
    READY: "可检索",
    FAILED: "索引失败",
    DELETED: "已删除",
  }[status]
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

async function loadCollections(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    collections.value = await api.knowledgeCollections()
    if (!collections.value.some((item) => item.id === selectedCollectionId.value)) {
      selectedCollectionId.value = collections.value.find(item => item.created_by === auth.user.value?.id)?.id || ""
    }
  } catch (value) {
    error.value = errorMessage(value)
  } finally {
    loading.value = false
  }
}

function scheduleRefresh(): void {
  clearTimeout(pollTimer)
  if (disposed) return
  if (progress.state.value === "denied") {
    documents.value = []
    error.value = "知识库访问权限已失效，请重新登录或刷新授权。"
    return
  }
  if (!hasProcessing.value) { progress.stop(); return }
  progress.start(selectedCollectionId.value)
  if (progress.state.value !== "live") {
    pollTimer = setTimeout(() => { void loadDocuments(true) }, 1500)
  }
}

watch(progress.state, scheduleRefresh)

async function refreshAll(): Promise<void> {
  progress.stop()
  await loadCollections()
  await loadDocuments()
}

async function openLibrary(id: string): Promise<void> {
  selectedCollectionId.value = id
  await nextTick()
  openedLibrary.value?.scrollIntoView?.({ block: "start", behavior: "smooth" })
}

async function loadDocuments(quiet = false): Promise<void> {
  if (!selectedCollectionId.value) {
    documents.value = []
    return
  }
  if (!quiet) documentsLoading.value = true
  error.value = ""
  const collectionId = selectedCollectionId.value
  try {
    const page = await api.knowledgeDocuments(collectionId)
    if (collectionId !== selectedCollectionId.value || disposed) return
    documents.value = page.items
    scheduleRefresh()
  } catch (value) {
    error.value = errorMessage(value)
    clearTimeout(pollTimer)
    if (value instanceof ApiError && [401, 403, 404].includes(value.status)) {
      documents.value = []
      progress.stop()
    } else if (!disposed) {
      // Transient failures must not permanently stop progress polling.
      pollTimer = setTimeout(() => { void loadDocuments(true) }, 4000)
    }
  } finally {
    documentsLoading.value = false
  }
}

function chooseFile(event: Event): void {
  const input = event.target as HTMLInputElement
  selectedFiles.value = Array.from(input.files ?? [])
  uploadResults.value = null
  notice.value = ""
}

async function uploadDocument(): Promise<void> {
  if (!selectedFiles.value.length || !selectedCollectionId.value || !configuration.value) return
  const config = configuration.value
  if (selectedFiles.value.length > config.max_upload_files) {
    error.value = `每批最多 ${config.max_upload_files} 个文件`
    return
  }
  if (selectedFiles.value.some(file => file.size > config.max_file_bytes)) {
    error.value = `单文件不能超过 ${formatBytes(config.max_file_bytes)}`
    return
  }
  if (selectedFiles.value.reduce((total, file) => total + file.size, 0) > config.max_batch_bytes) {
    error.value = `每批总大小不能超过 ${formatBytes(config.max_batch_bytes)}`
    return
  }
  uploading.value = true
  error.value = ""
  notice.value = ""
  try {
    const response = await api.uploadKnowledgeDocuments(selectedCollectionId.value, selectedFiles.value, splitSettings.value)
    uploadResults.value = response
    notice.value = `${response.accepted} 份文档已加入后台处理队列，${response.rejected} 份未接收。可继续使用其他功能。`
    selectedFiles.value = []
    if (fileInput.value) fileInput.value.value = ""
    await Promise.all([loadDocuments(), loadCollections()])
  } catch (value) {
    error.value = errorMessage(value)
  } finally {
    uploading.value = false
  }
}

async function searchKnowledge(): Promise<void> {
  if (query.value.trim().length < 2 || !selectedCollectionId.value) return
  searching.value = true
  error.value = ""
  result.value = null
  const revision = ++searchRevision
  const collectionId = selectedCollectionId.value
  try {
    const response = await api.searchKnowledge(
      collectionId,
      query.value.trim(),
      topK.value,
    )
    if (!disposed && revision === searchRevision) result.value = response
  } catch (value) {
    if (!disposed && revision === searchRevision) error.value = errorMessage(value)
  } finally {
    searching.value = false
  }
}

function chooseTopic(topic: string): void {
  query.value = topic.slice(0, 1000)
  result.value = null
  searchRevision++
  topicNotice.value = "已带入文档主题，可补充问题后点击检索。范围为当前知识库的全部文档。"
  queryInput.value?.focus({ preventScroll: true })
  queryInput.value?.scrollIntoView({ behavior: "smooth", block: "center" })
}

async function deleteDocument(): Promise<void> {
  if (!pendingDelete.value) return
  deleting.value = true
  error.value = ""
  try {
    const filename = pendingDelete.value.filename
    await api.deleteKnowledgeDocument(pendingDelete.value.id)
    pendingDelete.value = null
    result.value = null
    notice.value = `《${filename}》及对应向量已删除。`
    await Promise.all([loadDocuments(), loadCollections()])
  } catch (value) {
    error.value = errorMessage(value)
  } finally {
    deleting.value = false
  }
}

watch(selectedCollectionId, () => {
  progress.stop()
  clearTimeout(pollTimer)
  documents.value = []
  result.value = null
  expandedDocumentId.value = ""
  topicNotice.value = ""
  query.value = ""
  searchRevision++
  void loadDocuments()
})

onMounted(async () => {
  await loadCollections()
  try {
    configuration.value = await api.knowledgeConfiguration()
    splitSettings.value = { ...configuration.value.default_index_settings }
  } catch (value) {
    error.value = errorMessage(value)
  }
})
onUnmounted(() => { disposed = true; clearTimeout(pollTimer) })
</script>

<template>
  <div class="knowledge-page">
    <header class="knowledge-header">
      <div>
        <p class="section-label">
          ENTERPRISE KNOWLEDGE
        </p>
        <h1>企业知识库</h1>
        <p>管理自己的资料，按类别查找公共知识；引用始终保留文档来源。</p>
      </div>
      <div class="mock-indicator">
        <BookOpenCheck :size="18" />
        {{ configuration?.embedding_provider === "ollama" ? "本地 Ollama" : "Mock Embedding" }} · Chroma
        <span v-if="configuration"> · {{ configuration.embedding_model }}</span>
      </div>
    </header>

    <div
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </div>
    <div
      v-if="notice"
      class="inline-success"
      role="status"
    >
      {{ notice }}
    </div>

    <KnowledgeLibraryPanel
      :collections="collections"
      :selected-id="selectedCollectionId"
      @select="selectedCollectionId = $event"
      @open="openLibrary"
      @refresh="refreshAll"
    />

    <section
      v-if="loading"
      class="knowledge-state"
    >
      正在读取授权知识库…
    </section>
    <section
      v-else-if="collections.length === 0"
      class="knowledge-state"
    >
      <BookOpenCheck :size="28" />
      <h2>暂无可访问的知识库</h2>
      <p>创建自己的知识库，或浏览经过审核的公共知识库。</p>
    </section>
    <template v-else-if="selectedCollectionId">
      <section
        ref="openedLibrary"
        class="knowledge-toolbar"
      >
        <div class="opened-library">
          <span>当前打开</span><strong>{{ selectedCollection?.name || '请先选择知识库' }}</strong><small>{{ selectedCollection?.category_path?.join(' / ') }}</small>
        </div>
        <span class="permission-badge">
          {{ selectedCollection?.effective_permission }}
        </span>
        <button
          class="icon-button"
          type="button"
          title="刷新知识库"
          aria-label="刷新知识库"
          :disabled="loading || documentsLoading"
          @click="refreshAll"
        >
          <RefreshCw :size="18" />
        </button>
      </section>

      <div class="knowledge-layout">
        <section class="document-panel">
          <div class="panel-heading">
            <div>
              <p class="section-label">
                DOCUMENTS
              </p>
              <h2>知识文档</h2>
            </div>
            <span>{{ documents.length }} 份</span>
          </div>

          <p
            v-if="collectionLocked"
            class="library-readonly-note"
          >
            {{ selectedCollection?.pending_change_action ? '撤回或删除申请正在等待部门领导审批，期间资料保持原状并暂时只读。' : '当前知识库在公开审核中或已公开。已公开资料需由创建者申请撤回，经部门领导批准后才可编辑；删除资料同样需要审批。' }}
          </p>
          <form
            v-if="canWrite"
            class="batch-upload"
            @submit.prevent="uploadDocument"
          >
            <SplitSettings
              v-model="splitSettings"
              :disabled="uploading"
            />
            <p class="upload-hint">
              支持 PDF、TXT 和 Markdown。PDF 保留原始页码，扫描页自动尝试本地 OCR，可在文档详情核对识别文本。
            </p>
            <div class="upload-row">
              <label class="file-picker">
                <Upload :size="17" />
                <span>{{ selectedFiles.length ? `已选择 ${selectedFiles.length} 个文件` : "批量选择 PDF / TXT / MD" }}</span>
                <input
                  ref="fileInput"
                  type="file"
                  multiple
                  :disabled="uploading"
                  accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
                  @change="chooseFile"
                >
              </label>
              <button
                class="primary-button"
                type="submit"
                :disabled="!selectedFiles.length || uploading || !configuration"
              >
                {{ uploading ? "上传中…" : "批量上传并索引" }}
              </button>
            </div>
            <p
              v-if="configuration"
              class="upload-hint"
            >
              每批最多 {{ configuration.max_upload_files }} 个，单文件 {{ formatBytes(configuration.max_file_bytes) }}，每批合计 {{ formatBytes(configuration.max_batch_bytes) }}。
            </p>
            <ul
              v-if="selectedFiles.length"
              class="upload-file-list"
            >
              <li
                v-for="(file, index) in selectedFiles"
                :key="index"
              >
                {{ file.name }} · {{ formatBytes(file.size) }}
              </li>
            </ul>
            <ul
              v-if="uploadResults?.rejected"
              class="upload-file-list"
              role="status"
            >
              <li
                v-for="(item, index) in uploadResults.items.filter(item => item.error_code)"
                :key="index"
              >
                {{ item.filename }}：{{ item.message }}
              </li>
            </ul>
          </form>

          <p
            v-if="hasProcessing"
            class="progress-connection"
            role="status"
          >
            {{ progress.state.value === 'live' ? '进度实时更新中' : progress.state.value === 'connecting' ? '正在连接实时进度，自动刷新已开启…' : '正在恢复实时连接，当前使用自动刷新…' }}
          </p>

          <p
            v-if="documentsLoading"
            class="panel-placeholder"
          >
            正在读取文档…
          </p>
          <p
            v-else-if="documents.length === 0"
            class="panel-placeholder"
          >
            当前知识库还没有文档。
          </p>
          <div
            v-else
            class="document-list"
          >
            <article
              v-for="document in documents"
              :key="document.id"
              class="document-row"
            >
              <FileText :size="20" />
              <div>
                <button
                  class="document-name"
                  type="button"
                  :aria-expanded="expandedDocumentId === document.id"
                  :aria-controls="`document-guide-${document.id}`"
                  :disabled="document.status !== 'READY'"
                  @click="expandedDocumentId = expandedDocumentId === document.id ? '' : document.id"
                >
                  {{ document.filename }}
                  <ChevronDown
                    :size="16"
                    :class="{ 'guide-expanded': expandedDocumentId === document.id }"
                  />
                </button>
                <p>
                  {{ formatBytes(document.size_bytes) }} · {{ document.chunk_count }} 个片段 ·
                  {{ document.uploader.username }}
                </p>
                <p>{{ splitLabel(document.index_settings.split_mode) }} · {{ document.index_settings.chunk_size }} 字符</p>
                <KnowledgeProgress
                  v-if="['PENDING', 'INDEXING'].includes(document.status)"
                  :document="document"
                />
                <small v-if="document.status === 'READY' && document.index_stats.total_s">处理耗时 {{ document.index_stats.total_s }} 秒</small>
                <small v-if="document.error_code === 'DOCUMENT_DUPLICATE_TEXT'">已跳过索引</small>
                <small v-else-if="document.error_code">{{ document.error_code }}</small>
                <span
                  v-if="document.status === 'READY'"
                  class="document-guide-hint"
                >点击文件名查看目录与内容导览</span>
              </div>
              <span :class="['document-status', document.requires_reindex ? 'pending' : document.status.toLowerCase()]">
                {{ document.error_code === 'DOCUMENT_DUPLICATE_TEXT' ? '正文重复' : document.requires_reindex ? '模型已变更，待重建' : statusLabel(document.status) }}
              </span>
              <button
                v-if="canManage || canRequestDocumentDelete"
                class="icon-button danger-icon"
                type="button"
                :title="selectedCollection?.ever_public || selectedCollection?.visibility === 'PUBLIC' ? '申请删除文档' : '删除文档及向量'"
                :aria-label="selectedCollection?.ever_public || selectedCollection?.visibility === 'PUBLIC' ? '申请删除文档' : '删除文档及向量'"
                @click="requestDocumentDelete(document)"
              >
                <Trash2 :size="17" />
              </button>
              <DocumentGuide
                v-if="expandedDocumentId === document.id && document.status === 'READY'"
                :id="`document-guide-${document.id}`"
                :key="`${document.id}-${document.index_version}-${document.updated_at}`"
                :document-id="document.id"
                @topic="chooseTopic"
              />
            </article>
          </div>
        </section>

        <section class="search-panel">
          <div class="panel-heading">
            <div>
              <p class="section-label">
                RETRIEVAL TEST
              </p>
              <h2>引用检索</h2>
            </div>
            <FileSearch :size="22" />
          </div>
          <form
            class="knowledge-search-form"
            @submit.prevent="searchKnowledge"
          >
            <label for="knowledge-query">问题</label>
            <textarea
              id="knowledge-query"
              ref="queryInput"
              v-model="query"
              rows="3"
              maxlength="1000"
              placeholder="例如：笔记本超过一万元需要几级审批？"
            />
            <p
              v-if="topicNotice"
              class="guide-query-notice"
              role="status"
            >
              {{ topicNotice }}
            </p>
            <div class="top-k-control">
              <label for="top-k">返回片段</label>
              <input
                id="top-k"
                v-model.number="topK"
                type="range"
                min="1"
                max="10"
              >
              <output for="top-k">{{ topK }}</output>
            </div>
            <button
              class="primary-button"
              type="submit"
              :disabled="query.trim().length < 2 || searching"
            >
              <Search :size="17" />
              {{ searching ? "检索中…" : "检索知识库" }}
            </button>
          </form>

          <div
            v-if="result"
            class="search-result"
          >
            <div :class="['answer-box', { empty: !result.has_sufficient_evidence }]">
              <span>{{ result.source }} 检索</span>
              <p>{{ result.answer }}</p>
            </div>
            <div
              v-if="result.hits.length"
              class="citation-list"
            >
              <SourceCitation
                v-for="hit in result.hits"
                :key="hit.chunk_id"
                :hit="hit"
              />
            </div>
          </div>
        </section>
      </div>
    </template>

    <ConfirmDialog
      :open="Boolean(pendingDelete)"
      title="删除知识文档"
      :description="`删除《${pendingDelete?.filename || ''}》后，对应向量会同步移除，后续检索将立即不可见。`"
      confirm-label="删除文档"
      :busy="deleting"
      @cancel="pendingDelete = null"
      @confirm="deleteDocument"
    />
    <KnowledgeChangeDialog
      :target="documentChangeTarget"
      @close="documentChangeTarget = null"
      @saved="documentChangeSaved"
    />
  </div>
</template>
