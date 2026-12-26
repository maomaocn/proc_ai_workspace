<script setup lang="ts">
import { computed, onMounted, ref } from "vue"
import { BookOpen, CheckCheck, FolderTree, RefreshCw } from "@lucide/vue"
import { api, ApiError } from "../api/client"
import type { ChatSession, KnowledgeCategory, KnowledgeCollection } from "../api/types"
import { categoryBranch, categoryTree } from "../knowledge"

export interface KnowledgeScopeChange { knowledge_category_id: string | null; knowledge_collection_ids: string[] }
const props = defineProps<{ session?: ChatSession; busy: boolean; disabled?: boolean }>()
const emit = defineEmits<{ change: [scope: KnowledgeScopeChange] }>()
const categories = ref<KnowledgeCategory[]>([])
const libraries = ref<KnowledgeCollection[]>([])
const loading = ref(true)
const error = ref("")
const category = computed(() => props.session?.knowledge_category_id || "")
const selected = computed(() => props.session?.knowledge_collection_ids || [])
const roots = computed(() => categoryTree(categories.value).filter(row => row.depth === 0))
const root = computed(() => {
  let row = categories.value.find(item => item.id === category.value)
  while (row?.parent_id) row = categories.value.find(item => item.id === row?.parent_id)
  return row?.id || ""
})
const subcategories = computed(() => root.value ? categoryTree(categories.value).filter(row => categoryBranch(categories.value, root.value).has(row.id)) : [])
const visible = computed(() => {
  const branch = category.value ? categoryBranch(categories.value, category.value) : null
  return libraries.value.filter(row => !branch || (row.category_id && branch.has(row.category_id)))
})
const unavailable = computed(() => selected.value.filter(id => !libraries.value.some(row => row.id === id)).length)
async function reload() {
  loading.value = true; error.value = ""
  try { const [cats, rows] = await Promise.all([api.knowledgeCategories(), api.knowledgeCollections()]); categories.value = cats; libraries.value = rows }
  catch (caught) { error.value = caught instanceof ApiError ? caught.message : "知识库目录读取失败，请刷新重试" }
  finally { loading.value = false }
}
function chooseCategory(id: string) { emit("change", { knowledge_category_id: id || null, knowledge_collection_ids: [] }) }
function choose(ids: string[]) { emit("change", { knowledge_category_id: category.value || null, knowledge_collection_ids: ids }) }
function toggle(id: string) {
  const ids = selected.value.filter(value => visible.value.some(row => row.id === value))
  choose(ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id])
}
onMounted(reload)
</script>

<template>
  <section
    class="chat-knowledge-scope"
    aria-label="本次对话的知识库选择"
    :aria-busy="busy || loading"
  >
    <div class="chat-knowledge-heading">
      <div>
        <p class="overline">
          CHOOSE YOUR REFERENCES
        </p><h3><FolderTree :size="18" />选择资料分类与知识库</h3>
      </div><button
        class="icon-button"
        type="button"
        aria-label="刷新可选知识库"
        :disabled="busy"
        @click="reload"
      >
        <RefreshCw :size="16" />
      </button>
    </div>
    <p class="chat-knowledge-help">
      先选择一级类别，再勾选需要参考的知识库。切换分类会清空原选择；全不选时不检索知识库。
    </p>
    <p
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p>
    <p
      v-if="loading"
      class="panel-placeholder"
    >
      正在读取知识库目录…
    </p>
    <template v-else>
      <div
        class="chat-category-choices"
        aria-label="一级分类"
      >
        <button
          type="button"
          :class="{ active: !category }"
          :disabled="busy || disabled"
          @click="chooseCategory('')"
        >
          全部分类
        </button>
        <button
          v-for="(item, index) in roots"
          :key="item.id"
          type="button"
          :class="{ active: root === item.id }"
          :disabled="busy || disabled"
          @click="chooseCategory(item.id)"
        >
          <span>{{ index + 1 }}</span>{{ item.is_system ? item.name : `自定义 · ${item.name}` }}
        </button>
      </div>
      <label
        v-if="root"
        class="chat-subcategory"
      ><span>细分类别</span><select
        :value="category"
        :disabled="busy || disabled"
        @change="chooseCategory(($event.target as HTMLSelectElement).value)"
      ><option
        v-for="item in subcategories"
        :key="item.id"
        :value="item.id"
      >{{ '\u2003'.repeat(item.depth) }}{{ item.name }}</option></select></label>
      <div class="chat-knowledge-tools">
        <strong><BookOpen :size="15" />已选 {{ selected.length }} 个知识库</strong><div>
          <button
            type="button"
            :disabled="busy || disabled || !visible.length || visible.length > 50"
            @click="choose(visible.map(row => row.id))"
          >
            <CheckCheck :size="14" />全选当前分类
          </button><button
            type="button"
            :disabled="busy || disabled || !selected.length"
            @click="choose([])"
          >
            全不选
          </button>
        </div>
      </div>
      <p
        v-if="unavailable"
        class="inline-error"
      >
        {{ unavailable }} 个原选知识库已撤回或无权访问，请刷新目录后重新选择。
      </p>
      <p
        v-if="!visible.length"
        class="panel-placeholder"
      >
        当前分类暂无可用知识库，可在知识库页面创建个人资料或申请公开。
      </p>
      <div class="chat-knowledge-options">
        <label
          v-for="library in visible"
          :key="library.id"
          :class="{ selected: selected.includes(library.id) }"
        ><input
          type="checkbox"
          :checked="selected.includes(library.id)"
          :disabled="busy || disabled"
          @change="toggle(library.id)"
        ><span><strong>{{ library.name }}</strong><small>{{ library.category_path?.join(' / ') }} · {{ library.document_count }} 份文档 · {{ library.visibility === 'PUBLIC' ? '公共' : library.visibility === 'INTERNAL' ? '已授权共享' : '个人资料' }}</small></span></label>
      </div>
      <p
        class="chat-scope-state"
        role="status"
      >
        {{ busy ? '正在保存本次对话的选择…' : selected.length ? '需求检索与后续采购分析只参考这些知识库。' : '当前全不选：仅整理采购需求，不使用默认知识库兜底。' }}
      </p>
    </template>
  </section>
</template>
