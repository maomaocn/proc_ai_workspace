<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue"
import { BookOpen, FolderTree, Globe2, LockKeyhole, Pencil, Plus, RefreshCw, Trash2, X } from "@lucide/vue"
import { api, ApiError } from "../api/client"
import type { KnowledgeCategory, KnowledgeChangeAction, KnowledgeChangeRequest, KnowledgeCollection, KnowledgePublication } from "../api/types"
import { auth } from "../auth/store"
import { categoryBranch, categoryTree, knowledgeChangeLabel, publicationLabel } from "../knowledge"
import KnowledgeChangeDialog from "./KnowledgeChangeDialog.vue"
import KnowledgeCategoryDeleteDialog from './KnowledgeCategoryDeleteDialog.vue'

const props = defineProps<{ collections: KnowledgeCollection[]; selectedId: string }>()
const emit = defineEmits<{ select: [id: string]; open: [id: string]; refresh: [] }>()
const categories = ref<KnowledgeCategory[]>([])
const publications = ref<KnowledgePublication[]>([])
const changes = ref<KnowledgeChangeRequest[]>([])
const changeTarget = ref<{ id: string; name: string; action: KnowledgeChangeAction | "DELETE_PRIVATE" } | null>(null)
const changeReviewId = ref("")
const changeComment = ref("")
const changeReviewed = ref(false)
const categoryEditor = ref<HTMLFormElement | null>(null)
const tab = ref("mine")
const mineFilter = ref('all')
const selectedCategory = ref("")
const query = ref("")
const error = ref("")
const notice = ref("")
const busy = ref(false)
const showCreate = ref(false)
const showCategory = ref(false)
const editingCategoryId = ref('')
const categoryScope = ref<'PERSONAL' | 'SHARED'>('PERSONAL')
const deletingCategory = ref<KnowledgeCategory | null>(null)
const editingId = ref("")
const publishTarget = ref<KnowledgeCollection | null>(null)
const publishReason = ref("")
const dialog = ref<HTMLDialogElement | null>(null)
const dialogOpen = computed(() => showCreate.value || Boolean(publishTarget.value))
const form = reactive({ name: "", description: "", category_id: "" })
const categoryForm = reactive({ name: "", parent_id: "" })
const reviewId = ref("")
const reviewComment = ref("")
const reviewed = ref(false)
const admin = computed(() => auth.user.value?.roles.includes("ADMIN"))
const canManageCategories = computed(() => auth.user.value?.permissions ? auth.user.value.permissions.includes('knowledge:category:manage') : Boolean(admin.value || auth.user.value?.roles.includes('SUPER_ADMIN') || auth.user.value?.can_manage_knowledge_categories))
const canEditCategory = (category: KnowledgeCategory) => category.is_system ? canManageCategories.value : category.created_by === auth.user.value?.id
const canDeleteCategory = (category: KnowledgeCategory) => canEditCategory(category) && !(category.is_system && category.created_by === null)
const flat = computed(() => categoryTree(categories.value))
const owner = (library: KnowledgeCollection) => Boolean(auth.user.value?.id) && library.created_by === auth.user.value?.id
const mine = computed(() => props.collections.filter(owner))
function personalState(library: KnowledgeCollection) {
  if (library.publication_status === 'PENDING') return 'pending'
  if (library.is_shared || library.visibility === 'PUBLIC' || library.visibility === 'INTERNAL') return 'shared'
  return 'private'
}
const mineFilters = computed(() => [
  { id: 'all', label: '全部', count: mine.value.length },
  { id: 'private', label: '私人', count: mine.value.filter(row => personalState(row) === 'private').length },
  { id: 'shared', label: '已共享', count: mine.value.filter(row => personalState(row) === 'shared').length },
  { id: 'pending', label: '公开审核中', count: mine.value.filter(row => personalState(row) === 'pending').length },
])
const navCategories = computed(() => {
  if (tab.value !== 'mine') return flat.value
  const ids = new Set(categories.value.filter(cat => cat.is_system || cat.created_by === auth.user.value?.id).map(cat => cat.id))
  mine.value.forEach(row => { if (row.category_id) ids.add(row.category_id) })
  for (let depth = 0; depth < 6; depth++) categories.value.forEach(cat => { if (ids.has(cat.id) && cat.parent_id) ids.add(cat.parent_id) })
  return flat.value.filter(cat => ids.has(cat.id))
})
const editable = (library: KnowledgeCollection) => owner(library) && !library.pending_change_action && library.publication_status !== "PENDING" && library.visibility !== "PUBLIC"
const changesPending = computed(() => changes.value.filter(row => row.status === 'PENDING').length)
const canDecideChange = (row: KnowledgeChangeRequest) => row.status === 'PENDING' && row.approver_id === auth.user.value?.id && auth.user.value?.roles.includes('APPROVER')
const mineCount = computed(() => props.collections.filter(owner).length)
const publicCount = computed(() => props.collections.filter(row => row.visibility === "PUBLIC").length)
const pendingCount = computed(() => publications.value.filter(row => row.status === "PENDING").length)
const visible = computed(() => {
  const branch = selectedCategory.value ? categoryBranch(categories.value, selectedCategory.value) : null
  return props.collections.filter(row => {
    const scope = tab.value === 'all' || (tab.value === 'mine' ? owner(row) && (mineFilter.value === 'all' || personalState(row) === mineFilter.value) : tab.value === 'public' ? row.visibility === 'PUBLIC' : !owner(row) && row.visibility !== 'PUBLIC')
    return scope && (!branch || (row.category_id && branch.has(row.category_id))) && row.name.toLowerCase().includes(query.value.toLowerCase())
  })
})
watch([visible, () => props.selectedId], () => {
  // A just-created library may be selected before the refreshed collection list arrives.
  if (props.selectedId && !props.collections.some(row => row.id === props.selectedId)) return
  if (['mine', 'public', 'shared', 'all'].includes(tab.value) && !visible.value.some(row => row.id === props.selectedId)) {
    const next = visible.value[0]?.id || ''
    if (next !== props.selectedId) emit('select', next)
  }
})
watch(() => props.collections, () => { void reload() })
async function reload() {
  try {
    const [cats, requests, changeRequests] = await Promise.all([api.knowledgeCategories(), api.knowledgePublications(), api.knowledgeChangeRequests()])
    categories.value = cats
    publications.value = requests
    changes.value = changeRequests
    if (!form.category_id) form.category_id = cats.find(row => row.name === "通用资料")?.id || cats[0]?.id || ""
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : "分类或发布申请读取失败" }
}
async function openCategory(parentId = "", scope: 'PERSONAL' | 'SHARED' = 'PERSONAL') {
  if (scope === 'SHARED' && !canManageCategories.value) return
  categoryScope.value = scope
  editingCategoryId.value = ''
  categoryForm.parent_id = parentId; categoryForm.name = ""; showCategory.value = true
  await nextTick()
  categoryEditor.value?.scrollIntoView?.({ block: "center", behavior: "smooth" })
  categoryEditor.value?.querySelector('input')?.focus({ preventScroll: true })
}
async function editCategory(category: KnowledgeCategory) {
  if (!canEditCategory(category) || busy.value) return
  categoryScope.value = category.is_system ? 'SHARED' : 'PERSONAL'
  editingCategoryId.value = category.id
  categoryForm.name = category.name; categoryForm.parent_id = category.parent_id || ''; showCategory.value = true
  await nextTick()
  categoryEditor.value?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  categoryEditor.value?.querySelector('input')?.focus({ preventScroll: true })
}
function requestCategoryDelete(category: KnowledgeCategory) {
  if (busy.value || !canDeleteCategory(category)) return
  deletingCategory.value = category
}
async function categoryDeleted(category: KnowledgeCategory) {
  if (selectedCategory.value === category.id) selectedCategory.value = ''
  if (form.category_id === category.id) form.category_id = ''
  if (categoryForm.parent_id === category.id) categoryForm.parent_id = category.parent_id || ''
  if (editingCategoryId.value === category.id) { editingCategoryId.value = ''; showCategory.value = false }
  emit('refresh')
  await reload()
  notice.value = `已删除分类《${category.name}》，知识库和子分类均已保留。`
}
function switchScope(value: string) { tab.value = value; selectedCategory.value = ''; emit("select", visible.value[0]?.id || "") }
function switchMineFilter(value: string) { mineFilter.value = value; emit('select', visible.value[0]?.id || '') }
function switchCategory(value: string) { selectedCategory.value = value; emit("select", visible.value[0]?.id || "") }
function edit(library?: KnowledgeCollection) {
  if (busy.value || (library && !editable(library))) return
  error.value = ""; publishTarget.value = null
  if (library) emit("select", library.id)
  editingId.value = library?.id || ""
  form.name = library?.name || ""
  form.description = library?.description || ""
  form.category_id = library?.category_id || selectedCategory.value || categories.value.find(row => row.name === "通用资料")?.id || ""
  showCreate.value = true
}
function activate(library: KnowledgeCollection) {
  if (editable(library)) edit(library)
  else emit("open", library.id)
}
function requestPublication(library: KnowledgeCollection) {
  if (busy.value || !editable(library) || !library.document_count) return
  error.value = ""; showCreate.value = false; publishReason.value = ""; publishTarget.value = library
}
function closeDialog() {
  if (busy.value) return
  showCreate.value = false; publishTarget.value = null; error.value = ""
}
watch(dialogOpen, async open => {
  await nextTick()
  if (!dialog.value) return
  if (open && !dialog.value.open) dialog.value.showModal()
  else if (!open && dialog.value.open) dialog.value.close()
})
async function save() {
  if (busy.value) return
  busy.value = true; error.value = ""
  try {
    const row = editingId.value ? await api.updateKnowledgeCollection(editingId.value, { ...form }) :
      await api.createKnowledgeCollection(form.name.trim(), { category_id: form.category_id || undefined, description: form.description })
    showCreate.value = false; tab.value = 'mine'; mineFilter.value = 'all'; selectedCategory.value = ""
    emit("refresh"); emit("select", row.id)
    notice.value = `已保存个人知识库《${row.name}》`
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : "知识库保存失败" }
  finally { busy.value = false }
}
async function saveCategory() {
  if (busy.value || (categoryScope.value === 'SHARED' && !canManageCategories.value)) return
  busy.value = true; error.value = ""
  try {
    const editing = Boolean(editingCategoryId.value)
    const row = editing ? await api.updateKnowledgeCategory(editingCategoryId.value, categoryForm.name.trim()) : await api.createKnowledgeCategory(categoryForm.name.trim(), categoryForm.parent_id || null, categoryScope.value)
    await reload(); showCategory.value = false; categoryForm.name = ""; form.category_id = row.id; selectedCategory.value = row.id; tab.value = 'mine'
    editingCategoryId.value = ''; notice.value = `已${editing ? '修改' : '创建'}分类《${row.name}》`
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : "分类创建失败" }
  finally { busy.value = false }
}
async function publish() {
  if (!publishTarget.value || busy.value) return
  busy.value = true; error.value = ""
  try {
    await api.applyKnowledgePublication(publishTarget.value.id, publishReason.value.trim())
    publishTarget.value = null; publishReason.value = ""; emit("refresh"); await reload()
    notice.value = "公开申请已提交，管理员通过后才会进入公共知识库。"
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : "公开申请失败" }
  finally { busy.value = false }
}
async function withdraw(library: KnowledgeCollection) {
  if (library.visibility === 'PUBLIC') {
    changeTarget.value = { id: library.id, name: library.name, action: 'WITHDRAW_PUBLICATION' }
    return
  }
  if (busy.value) return
  busy.value = true; error.value = ""
  try { await api.withdrawKnowledgePublication(library.id); emit("refresh"); await reload(); notice.value = "已取消公开申请，可继续编辑个人资料。" }
  catch (caught) { error.value = caught instanceof ApiError ? caught.message : "撤回失败" }
  finally { busy.value = false }
}
function requestDelete(library: KnowledgeCollection) {
  changeTarget.value = { id: library.id, name: library.name, action: library.ever_public || library.visibility === 'PUBLIC' ? 'DELETE_COLLECTION' : 'DELETE_PRIVATE' }
}
async function changeSaved(message: string) {
  notice.value = message; emit('refresh'); await reload()
}
async function decideChange(row: KnowledgeChangeRequest, action: 'APPROVE' | 'REJECT') {
  if (busy.value || !changeReviewed.value || changeComment.value.trim().length < 2) return
  busy.value = true; error.value = ''
  try {
    await api.decideKnowledgeChange(row.id, action, changeComment.value.trim())
    changeReviewId.value = ''; changeComment.value = ''; changeReviewed.value = false
    await reload(); emit('refresh')
    notice.value = action === 'APPROVE' ? `审批已通过，已执行${knowledgeChangeLabel(row.action)}。` : '申请已驳回，资料和公开范围保持原状。'
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '审批失败' }
  finally { busy.value = false }
}
async function decide(id: string, action: "APPROVE" | "REJECT") {
  if (busy.value || !reviewed.value || reviewComment.value.trim().length < 2) return
  busy.value = true; error.value = ""
  try {
    await api.decideKnowledgePublication(id, action, reviewComment.value.trim())
    reviewId.value = ""; reviewComment.value = ""; reviewed.value = false
    await reload(); emit("refresh"); notice.value = action === 'APPROVE' ? "审核通过，知识库已进入公共目录。" : "已驳回申请，资料继续保持原有访问权限。"
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : "审核失败" }
  finally { busy.value = false }
}
onMounted(reload)
</script>

<template>
  <section
    class="library-catalog"
    aria-label="知识库分类与发布"
  >
    <div class="library-catalog-heading">
      <div>
        <p class="overline">
          KNOWLEDGE LIBRARIES
        </p><h2>让资料各归其类</h2><p>个人资料自行管理，经过审核后再与团队公开分享。</p>
      </div>
      <div class="library-toolbar-actions">
        <button
          class="secondary-button"
          type="button"
          @click="openCategory()"
        >
          <FolderTree :size="16" />新建个人分类
        </button>
        <button
          v-if="canManageCategories"
          class="secondary-button"
          type="button"
          @click="openCategory('', 'SHARED')"
        >
          <FolderTree :size="16" />新建公共分类
        </button>
        <button
          class="primary-button"
          type="button"
          @click="edit()"
        >
          <Plus :size="17" />创建个人知识库
        </button>
      </div>
    </div>
    <p
      v-if="error && !dialogOpen"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p>
    <p
      v-if="notice"
      class="inline-success"
      role="status"
    >
      {{ notice }}
    </p>
    <form
      v-if="showCategory"
      ref="categoryEditor"
      class="library-inline-form"
      @submit.prevent="saveCategory"
    >
      <label>分类名称<input
        v-model="categoryForm.name"
        maxlength="80"
        required
        placeholder="例如：电子耗材"
      ></label>
      <label>上级分类<select
        v-model="categoryForm.parent_id"
        :disabled="Boolean(editingCategoryId)"
      ><option value="">一级分类</option><option
        v-for="cat in flat.filter(c => c.depth < 5 && (c.is_system || (categoryScope === 'PERSONAL' && c.created_by === auth.user.value?.id)))"
        :key="cat.id"
        :value="cat.id"
      >{{ '\u2003'.repeat(cat.depth) }}{{ cat.name }}</option></select></label>
      <button
        class="primary-button"
        type="submit"
        :disabled="busy || !categoryForm.name.trim()"
      >
        {{ editingCategoryId ? '保存分类名称' : '保存分类' }}
      </button>
      <button
        class="secondary-button"
        type="button"
        :disabled="busy"
        @click="showCategory = false"
      >
        取消
      </button>
      <small>{{ categoryScope === 'PERSONAL' ? '个人分类：由你自行新增和修改，用于整理自己的知识库。' : '公共分类：供团队共同使用，仅管理员、超级管理员或指定人员可以新增、修改。' }}最多六级。</small>
    </form>
    <dialog
      ref="dialog"
      class="library-dialog"
      aria-labelledby="library-dialog-title"
      @cancel.prevent="closeDialog"
    >
      <button
        class="icon-button dialog-close"
        type="button"
        aria-label="关闭知识库弹窗"
        :disabled="busy"
        @click="closeDialog"
      >
        <X :size="18" />
      </button>
      <h2 id="library-dialog-title">
        {{ publishTarget ? `申请公开《${publishTarget.name}》` : editingId ? '编辑知识库信息' : '创建个人知识库' }}
      </h2>
      <p
        v-if="error"
        class="inline-error"
        role="alert"
      >
        {{ error }}
      </p>
      <form
        v-if="showCreate"
        class="library-inline-form"
        @submit.prevent="save"
      >
        <label>知识库名称<input
          v-model="form.name"
          autofocus
          required
          maxlength="120"
          placeholder="例如：研发设备选型资料"
        ></label>
        <label>所属分类<select
          v-model="form.category_id"
          required
        ><option
          value=""
          disabled
        >请选择分类</option><option
          v-for="cat in flat"
          :key="cat.id"
          :value="cat.id"
        >{{ '\u2003'.repeat(cat.depth) }}{{ cat.name }}</option></select></label>
        <label class="wide-field">资料说明<textarea
          v-model="form.description"
          rows="2"
          maxlength="1000"
          placeholder="说明资料用途和适用范围"
        /></label>
        <div class="library-toolbar-actions">
          <button
            class="primary-button"
            type="submit"
            :disabled="busy || !form.name.trim()"
          >
            {{ editingId ? '保存知识库信息' : '创建知识库' }}
          </button><button
            class="secondary-button"
            type="button"
            :disabled="busy"
            @click="closeDialog"
          >
            取消
          </button>
        </div>
        <small>新知识库仅自己和管理员可见；公开分享需要另行提交审核。</small>
      </form>
      <form
        v-if="publishTarget"
        class="library-inline-form publication-form"
        @submit.prevent="publish"
      >
        <div><p>审核期间及公开后资料只读。已公开资料需申请撤回，经部门领导批准后才可编辑；删除也需审批。通过公开审核后所有已登录用户可读取。</p></div>
        <label>公开说明<textarea
          v-model="publishReason"
          autofocus
          rows="2"
          minlength="2"
          maxlength="1000"
          required
          placeholder="说明这份资料适合公开共享的原因"
        /></label>
        <div class="library-toolbar-actions">
          <button
            class="primary-button"
            type="submit"
            :disabled="busy || publishReason.trim().length < 2"
          >
            提交公开审核
          </button><button
            class="secondary-button"
            type="button"
            :disabled="busy"
            @click="closeDialog"
          >
            返回
          </button>
        </div>
      </form>
    </dialog>
    <nav
      class="library-tabs"
      aria-label="知识库范围"
    >
      <button
        type="button"
        :class="{ active: tab === 'mine' }"
        @click="switchScope('mine')"
      >
        <LockKeyhole :size="15" />我的知识库 <span>{{ mineCount }}</span>
      </button>
      <button
        type="button"
        :class="{ active: tab === 'public' }"
        @click="switchScope('public')"
      >
        <Globe2 :size="15" />公共知识库 <span>{{ publicCount }}</span>
      </button>
      <button
        type="button"
        :class="{ active: tab === 'shared' }"
        @click="switchScope('shared')"
      >
        共享与授权
      </button>
      <button
        v-if="admin"
        type="button"
        :class="{ active: tab === 'reviews' }"
        @click="switchScope('reviews')"
      >
        公开发布审核 <span>{{ pendingCount }}</span>
      </button>
      <button
        type="button"
        :class="{ active: tab === 'all' }"
        @click="switchScope('all')"
      >
        全部 <span>{{ collections.length }}</span>
      </button>
      <button
        type="button"
        :class="{ active: tab === 'changes' }"
        @click="switchScope('changes')"
      >
        撤回与删除申请 <span>{{ changesPending }}</span>
      </button>
    </nav>
    <div
      v-if="tab === 'changes'"
      class="publication-inbox"
    >
      <p>已公开知识库的撤回与删除，均由指定的本部门领导审批。申请人可在此查看进度；待审或驳回不会改变资料。</p>
      <p
        v-if="!changes.length"
        class="panel-placeholder"
      >
        暂无撤回或删除申请。
      </p>
      <article
        v-for="request in changes"
        :key="request.id"
        class="publication-request"
      >
        <header><h3>{{ knowledgeChangeLabel(request.action) }} · {{ request.collection_name }}</h3><span class="permission-badge">{{ ({ PENDING: '待领导审批', APPROVED: '已批准并执行', REJECTED: '已驳回' })[request.status] }}</span></header>
        <p>申请人：{{ request.applicant_name }} · 部门领导：{{ request.approver_name }}</p>
        <p>{{ request.snapshot.category_path.join(' / ') }} · {{ request.snapshot.documents.length }} 份文档</p>
        <p v-if="request.document_id">
          目标文档：{{ request.snapshot.documents.find(doc => doc.id === request.document_id)?.filename }}
        </p>
        <p>申请原因：{{ request.reason }}</p>
        <p v-if="request.review_comment">
          审批意见：{{ request.review_comment }}
        </p>
        <div class="library-toolbar-actions">
          <button
            v-if="request.status === 'PENDING'"
            class="secondary-button"
            type="button"
            @click="emit('open', request.collection_id)"
          >
            查看知识库资料
          </button>
          <button
            v-if="canDecideChange(request)"
            class="primary-button"
            type="button"
            :disabled="busy"
            @click="changeReviewId = request.id; changeComment = ''; changeReviewed = false"
          >
            审批此申请
          </button>
        </div>
        <form
          v-if="changeReviewId === request.id"
          class="publication-review"
          @submit.prevent="decideChange(request, 'APPROVE')"
        >
          <label>审批意见<textarea
            v-model="changeComment"
            required
            minlength="2"
            maxlength="1000"
          /></label>
          <label class="checkbox-label"><input
            v-model="changeReviewed"
            type="checkbox"
          >我已核对资料及影响，确认批准后将执行{{ knowledgeChangeLabel(request.action) }}</label>
          <div class="library-toolbar-actions">
            <button
              class="danger-button"
              type="submit"
              :disabled="busy || !changeReviewed || changeComment.trim().length < 2"
            >
              批准{{ knowledgeChangeLabel(request.action) }}
            </button>
            <button
              class="secondary-button"
              type="button"
              :disabled="busy || !changeReviewed || changeComment.trim().length < 2"
              @click="decideChange(request, 'REJECT')"
            >
              驳回申请
            </button>
          </div>
        </form>
      </article>
    </div>
    <div
      v-else-if="tab === 'reviews'"
      class="publication-inbox"
    >
      <p>仅管理员审核，申请人不能审核自己提交的知识库。核对分类、全部文档及公开说明后作出决定。</p>
      <p
        v-if="!publications.length"
        class="panel-placeholder"
      >
        暂无公开申请。
      </p>
      <article
        v-for="request in publications"
        :key="request.id"
        class="publication-request"
      >
        <header><h3>{{ request.collection_name }}</h3><span class="permission-badge">{{ ({ PENDING: '待审核', APPROVED: '已通过', REJECTED: '已驳回', WITHDRAWN: '已撤回' })[request.status] }}</span></header>
        <p>{{ request.applicant_name }} · {{ request.snapshot.category_path.join(' / ') }} · {{ request.snapshot.documents.length }} 份文档</p>
        <p>{{ request.reason }}</p><ul>
          <li
            v-for="doc in request.snapshot.documents"
            :key="doc.id"
          >
            {{ doc.filename }}
          </li>
        </ul>
        <p v-if="request.review_comment">
          审核意见：{{ request.review_comment }}
        </p>
        <div class="library-toolbar-actions">
          <button
            class="secondary-button"
            type="button"
            @click="tab = 'shared'; emit('open', request.collection_id)"
          >
            查看文档与原文
          </button><button
            v-if="request.status === 'PENDING' && request.applicant_id !== auth.user.value?.id"
            class="primary-button"
            type="button"
            @click="reviewId = request.id; reviewed = false; reviewComment = ''"
          >
            审核公开申请
          </button>
        </div>
        <form
          v-if="reviewId === request.id"
          class="publication-review"
          @submit.prevent="decide(request.id, 'APPROVE')"
        >
          <label>审核意见<textarea
            v-model="reviewComment"
            required
            minlength="2"
            maxlength="1000"
          /></label>
          <label class="checkbox-label"><input
            v-model="reviewed"
            type="checkbox"
          >我已核对本次申请的文档、分类与公开范围</label>
          <div class="library-toolbar-actions">
            <button
              class="primary-button"
              type="submit"
              :disabled="busy || !reviewed || reviewComment.trim().length < 2"
            >
              批准公开
            </button><button
              class="secondary-button"
              type="button"
              :disabled="busy || !reviewed || reviewComment.trim().length < 2"
              @click="decide(request.id, 'REJECT')"
            >
              驳回申请
            </button>
          </div>
        </form>
      </article>
    </div>
    <div
      v-else
      class="library-catalog-body"
    >
      <aside
        class="library-category-nav"
        aria-label="知识库分类树"
      >
        <button
          type="button"
          :class="{ active: !selectedCategory }"
          @click="switchCategory('')"
        >
          全部分类
        </button>
        <div
          v-for="cat in navCategories"
          :key="cat.id"
          class="library-category-row"
        >
          <button
            type="button"
            :style="{ paddingLeft: `${.8 + cat.depth * .85}rem` }"
            :class="{ active: selectedCategory === cat.id }"
            :aria-pressed="selectedCategory === cat.id"
            @click="switchCategory(cat.id)"
          >
            {{ cat.name }}<small v-if="!cat.is_system">{{ cat.created_by === auth.user.value?.id ? '个人分类' : '资料所属分类' }}</small>
          </button>
          <button
            v-if="canEditCategory(cat) && cat.depth < 5"
            class="category-add-child"
            type="button"
            :aria-label="`在${cat.name}下新建子类别`"
            :title="`在${cat.name}下新建子类别`"
            :disabled="busy"
            @click="openCategory(cat.id, cat.is_system ? 'SHARED' : 'PERSONAL')"
          >
            <Plus :size="15" />
          </button>
          <button
            v-if="canEditCategory(cat)"
            class="category-edit"
            type="button"
            :aria-label="`修改分类：${cat.name}`"
            :title="`修改分类：${cat.name}`"
            :disabled="busy"
            @click="editCategory(cat)"
          >
            <Pencil :size="14" />
          </button>
          <button
            v-if="canDeleteCategory(cat)"
            class="category-delete"
            type="button"
            :aria-label="`删除分类：${cat.name}`"
            :title="`删除分类：${cat.name}`"
            :disabled="busy"
            @click="requestCategoryDelete(cat)"
          >
            <Trash2 :size="14" />
          </button>
        </div>
      </aside>
      <div class="library-catalog-main">
        <nav
          v-if="tab === 'mine'"
          class="library-owner-filters"
          aria-label="我的知识库共享状态"
        >
          <button
            v-for="filter in mineFilters"
            :key="filter.id"
            type="button"
            :class="{ active: mineFilter === filter.id }"
            :aria-pressed="mineFilter === filter.id"
            @click="switchMineFilter(filter.id)"
          >
            {{ filter.label }} <span>{{ filter.count }}</span>
          </button>
        </nav>
        <p
          v-if="tab === 'mine'"
          class="library-scope-note"
        >
          仅显示你本人创建的知识库；已共享的资料也归你管理。
        </p>
        <p
          v-else-if="tab === 'all'"
          class="library-scope-note"
        >
          汇总你有权访问的个人、公共及授权知识库。
        </p>
        <div class="library-list-tools">
          <label>查找知识库<input
            v-model="query"
            placeholder="按名称筛选"
          ></label><button
            class="icon-button"
            type="button"
            aria-label="刷新分类和公开申请"
            @click="reload(); emit('refresh')"
          >
            <RefreshCw :size="17" />
          </button>
        </div>
        <p
          v-if="!visible.length"
          class="panel-placeholder"
        >
          当前范围暂无知识库。可以创建个人知识库，或切换到公共知识库浏览。
        </p>
        <div class="library-card-grid">
          <article
            v-for="library in visible"
            :key="library.id"
            :class="['library-card', { selected: library.id === selectedId }]"
          >
            <button
              class="library-card-select"
              type="button"
              :aria-label="`${editable(library) ? '编辑知识库' : '查看知识库'}：${library.name}`"
              :aria-haspopup="editable(library) ? 'dialog' : undefined"
              :disabled="busy"
              @click="activate(library)"
            >
              <BookOpen :size="21" /><strong>{{ library.name }}</strong>
            </button>
            <p>{{ library.description || '尚未填写资料说明' }}</p>
            <small>{{ library.category_path?.join(' / ') || '通用资料' }}</small>
            <div class="library-card-meta">
              <span>{{ library.document_count }} 份文档 · {{ library.creator_name || '创建者' }}</span><span>{{ (library.is_shared || library.visibility === 'INTERNAL') && library.visibility !== 'PUBLIC' && library.publication_status !== 'PENDING' ? '已授权共享' : publicationLabel(library.publication_status) }}</span>
            </div>
            <p
              v-if="library.pending_change_action"
              class="library-change-pending"
              role="status"
            >
              {{ knowledgeChangeLabel(library.pending_change_action) }}待领导审批 · 资料保留
            </p>
            <div
              class="library-card-actions"
            >
              <button
                type="button"
                :disabled="busy"
                @click.stop="emit('open', library.id)"
              >
                查看文档
              </button>
              <template v-if="owner(library) && (library.publication_status === 'PENDING' || library.visibility === 'PUBLIC')">
                <button
                  type="button"
                  :disabled="busy || Boolean(library.pending_change_action)"
                  @click.stop="withdraw(library)"
                >
                  {{ library.visibility === 'PUBLIC' ? '申请撤回公开' : '撤回公开申请' }}
                </button>
              </template>
              <button
                v-if="owner(library) && library.publication_status !== 'PENDING'"
                class="library-delete-action"
                type="button"
                :disabled="busy || Boolean(library.pending_change_action)"
                @click.stop="requestDelete(library)"
              >
                {{ library.ever_public || library.visibility === 'PUBLIC' ? '申请删除' : '删除知识库' }}
              </button>
              <template v-if="editable(library)">
                <button
                  type="button"
                  :disabled="busy"
                  @click.stop="edit(library)"
                >
                  编辑信息
                </button><button
                  type="button"
                  :disabled="busy || !library.document_count"
                  :title="library.document_count ? '填写说明后提交公开审核' : '请先上传文档并完成索引'"
                  @click.stop="requestPublication(library)"
                >
                  申请公开
                </button>
              </template>
              <small v-if="library.publication_status === 'REJECTED'">{{ publications.find(p => p.id === library.latest_publication_id)?.review_comment }}</small>
            </div>
          </article>
        </div>
      </div>
    </div>
    <KnowledgeCategoryDeleteDialog
      :target="deletingCategory"
      :parent-name="categories.find(category => category.id === deletingCategory?.parent_id)?.name || ''"
      @close="deletingCategory = null"
      @deleted="categoryDeleted"
    />
    <KnowledgeChangeDialog
      :target="changeTarget"
      @close="changeTarget = null"
      @saved="changeSaved"
    />
  </section>
</template>
