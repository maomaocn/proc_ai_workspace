<script setup lang="ts">
import { ArrowUpRight, ListTree, RefreshCw } from "@lucide/vue"
import { onMounted, onUnmounted, ref } from "vue"
import { api, ApiError } from "../api/client"
import type { KnowledgeDocumentGuide } from "../api/types"

const props = defineProps<{ documentId: string }>()
const emit = defineEmits<{ topic: [query: string] }>()
const guide = ref<KnowledgeDocumentGuide | null>(null)
const loading = ref(true)
const error = ref("")
let disposed = false
async function load() {
  loading.value = true; error.value = ""; guide.value = null
  try {
    const response = await api.knowledgeDocumentGuide(props.documentId)
    if (!disposed) guide.value = response
  } catch (caught) {
    if (!disposed) error.value = caught instanceof ApiError ? caught.message : "内容导览读取失败，请重试"
  } finally { if (!disposed) loading.value = false }
}
onMounted(load)
onUnmounted(() => { disposed = true })
</script>

<template>
  <section
    class="document-guide"
    aria-label="文档内容导览"
    :aria-busy="loading"
  >
    <p
      v-if="loading"
      role="status"
    >
      正在读取文档目录与内容…
    </p>
    <div
      v-else-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
      <button
        class="text-button"
        type="button"
        @click="load"
      >
        <RefreshCw :size="14" />重试
      </button>
    </div>
    <template v-else-if="guide">
      <div class="document-guide-heading">
        <strong><ListTree :size="16" />内容导览</strong>
        <RouterLink :to="{ name: 'knowledge-document', params: { documentId } }">
          查看全文<ArrowUpRight :size="14" />
        </RouterLink>
      </div>
      <div class="document-overview">
        <span>内容预览 · 原文摘录</span>
        <p>{{ guide.overview || '暂无可预览的正文。' }}</p>
      </div>
      <h3>{{ guide.mode === 'HEADINGS' ? '文档目录' : '正文主题摘录' }}</h3>
      <p class="document-guide-note">
        {{ guide.mode === 'HEADINGS' ? '根据正文标题识别，可能与原文件目录存在差异。' : '未识别到明确标题，以下摘录取自正文不同位置。' }}
        点击主题带入右侧问题框，再编辑或检索当前知识库。
      </p>
      <p
        v-if="guide.truncated"
        class="document-guide-note"
      >
        共识别 {{ guide.total_entries }} 个标题，均匀展示其中 {{ guide.entries.length }} 个；完整内容可查看全文。
      </p>
      <ol
        v-if="guide.entries.length"
        class="document-guide-entries"
        aria-label="可检索的文档主题"
      >
        <li
          v-for="(entry, index) in guide.entries"
          :key="`${entry.chunk_id}-${index}`"
        >
          <button
            type="button"
            :class="{ 'subtopic': entry.level > 1 }"
            :title="entry.excerpt"
            @click="emit('topic', entry.title)"
          >
            <span>{{ entry.title }}</span>
            <span class="guide-page">{{ entry.page_number ? `第 ${entry.page_number} 页` : `片段 ${entry.chunk_index + 1}` }}</span>
            <ArrowUpRight :size="14" />
          </button>
        </li>
      </ol>
      <p
        v-else
        class="document-guide-note"
      >
        暂无可用主题，可查看全文后输入检索问题。
      </p>
    </template>
  </section>
</template>
