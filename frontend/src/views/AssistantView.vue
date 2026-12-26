<script setup lang="ts">
import { Archive, ArrowDown, ArrowUp, Bot, ChevronsDown, ChevronsUp, MessageSquarePlus, Send, Trash2, UserRound, X, PanelLeftClose, PanelLeftOpen } from "@lucide/vue"
import { computed, onMounted, reactive, ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import { api, ApiError } from "../api/client"
import type { AgentEvent, ChatMessage, ChatSession, ChatSessionMove, ChatTurn, PurchaseIntent } from "../api/types"
import ConfirmDialog from "../components/ConfirmDialog.vue"
import IntentDraftCard from "../components/IntentDraftCard.vue"
import RunEventFeed from "../components/RunEventFeed.vue"
import KnowledgeScopePicker, { type KnowledgeScopeChange } from "../components/KnowledgeScopePicker.vue"
import SourceCitation from "../components/SourceCitation.vue"
import ProcurementProgressCard from "../components/ProcurementProgressCard.vue"
import { useSessionProcurements } from "../composables/useSessionProcurements"
import { useLayoutPreference } from '../composables/useLayoutPreference'

const route = useRoute()
const router = useRouter()
const sessions = ref<ChatSession[]>([])
const messages = ref<ChatMessage[]>([])
const drafts = reactive<Record<string, string>>({})
const loadingSessions = ref(true)
const loadingMessages = ref(false)
const sending = ref(false)
const selectingKnowledge = ref(false)
const confirmingId = ref("")
const progressBusy = ref(false)
const knowledgeExpanded = ref(false)
const confirmationErrors = ref<Record<string, string>>({})
const error = ref("")
const eventError = ref("")
const runEvents = ref<AgentEvent[]>([])
const selectedIds = ref<string[]>([])
const deleteTargets = ref<string[]>([])
const managingHistory = ref(false)
const historyError = ref("")
const historyNotice = ref("")
const historyExpanded = ref(false)
const historyCollapsed = useLayoutPreference('eah.layout.conversationsCollapsed')
const historyBusy = computed(() => managingHistory.value || loadingSessions.value || sending.value || selectingKnowledge.value || Boolean(confirmingId.value) || progressBusy.value)
const progressRun = computed(() => [...messages.value].reverse().find(row => row.sender === 'ASSISTANT')?.payload_json?.kind === 'PROCUREMENT_PROGRESS')
watch(progressRun, value => { if (value) knowledgeExpanded.value = false })
const selectedSet = computed(() => new Set(selectedIds.value))
const allSelected = computed(() => sessions.value.length > 0 && selectedIds.value.length === sessions.value.length)
const canMoveUp = computed(() => sessions.value.some((row, index) => selectedSet.value.has(row.id) && index > 0 && !selectedSet.value.has(sessions.value[index - 1]!.id)))
const canMoveDown = computed(() => sessions.value.some((row, index) => selectedSet.value.has(row.id) && index < sessions.value.length - 1 && !selectedSet.value.has(sessions.value[index + 1]!.id)))

const activeSessionId = computed(() => typeof route.params.sessionId === "string"
  ? route.params.sessionId
  : "")
const activeSession = computed(() => sessions.value.find(item => item.id === activeSessionId.value))
const input = computed({
  get: () => drafts[activeSessionId.value] || "",
  set: (value: string) => { drafts[activeSessionId.value] = value },
})
const pendingTurn = ref<{ sessionId: string; content: string; opening: boolean } | null>(null)
const visiblePending = computed(() => {
  const turn = pendingTurn.value
  return turn && (turn.sessionId === activeSessionId.value || (turn.opening && !activeSessionId.value))
    ? turn : null
})
const chatStarted = computed(() => messages.value.length > 0 || Boolean(visiblePending.value))
const purchaseProgress = useSessionProcurements(activeSessionId)
let messageRequest = 0
let eventRequest = 0

function errorMessage(caught: unknown, fallback: string): string {
  return caught instanceof ApiError ? caught.message : fallback
}

async function loadSessions(): Promise<void> {
  loadingSessions.value = true
  error.value = ""
  try {
    const first = await api.sessions()
    const rows = [...first.items]
    for (let page = 2; rows.length < first.total; page++) {
      const next = await api.sessions(page)
      if (!next.items.length) break
      rows.push(...next.items)
    }
    sessions.value = rows
    selectedIds.value = selectedIds.value.filter(id => rows.some(row => row.id === id))
  } catch (caught) {
    error.value = errorMessage(caught, "无法读取会话")
  } finally {
    loadingSessions.value = false
  }
}

function toggleSelected(id: string) {
  if (historyBusy.value) return
  selectedIds.value = selectedSet.value.has(id) ? selectedIds.value.filter(value => value !== id) : [...selectedIds.value, id]
}
function toggleAll() {
  if (!historyBusy.value) selectedIds.value = allSelected.value ? [] : sessions.value.map(row => row.id)
}
async function moveSelected(action: ChatSessionMove) {
  if (historyBusy.value || !selectedIds.value.length) return
  managingHistory.value = true; historyError.value = ''; historyNotice.value = ''
  try {
    sessions.value = await api.moveSessions([...selectedIds.value], action)
    selectedIds.value = selectedIds.value.filter(id => sessions.value.some(row => row.id === id))
    historyNotice.value = '会话顺序已保存。'
  } catch (caught) { historyError.value = errorMessage(caught, '会话移动失败，请重试') }
  finally { managingHistory.value = false }
}
function requestDelete() {
  if (historyBusy.value || !selectedIds.value.length) return
  historyError.value = ''; deleteTargets.value = [...selectedIds.value]
}
async function deleteSelected() {
  if (historyBusy.value || !deleteTargets.value.length) return
  managingHistory.value = true; historyError.value = ''; historyNotice.value = ''
  try {
    const activeId = activeSessionId.value
    const activeIndex = sessions.value.findIndex(row => row.id === activeId)
    const response = await api.deleteSessions([...deleteTargets.value])
    const removed = new Set(response.deleted_ids)
    sessions.value = sessions.value.filter(row => !removed.has(row.id))
    selectedIds.value = selectedIds.value.filter(id => !removed.has(id))
    deleteTargets.value = []
    if (removed.has(activeId)) {
      messages.value = []; runEvents.value = []; input.value = ''; eventError.value = ''
      const next = sessions.value[Math.min(Math.max(activeIndex, 0), sessions.value.length - 1)]
      await router.push(next ? `/assistant/${next.id}` : '/assistant')
    }
    historyNotice.value = `已删除 ${removed.size} 条会话记录。`
  } catch (caught) { historyError.value = errorMessage(caught, '会话删除失败，请重试') }
  finally { managingHistory.value = false }
}

async function loadMessages(sessionId: string): Promise<void> {
  const current = ++messageRequest
  loadingMessages.value = true
  try {
    const response = await api.messages(sessionId)
    if (current !== messageRequest || activeSessionId.value !== sessionId) return
    const savedIds = new Set(response.items.map(message => message.id))
    messages.value = [...response.items, ...messages.value.filter(message => !savedIds.has(message.id))]
    const latestRunId = [...messages.value].reverse().find(item => item.run_id)?.run_id
    if (latestRunId) void loadRunEvents(latestRunId)
  } catch (caught) {
    if (current === messageRequest && activeSessionId.value === sessionId && !visiblePending.value) {
      error.value ||= errorMessage(caught, "无法读取消息")
    }
  } finally {
    if (current === messageRequest) loadingMessages.value = false
  }
}

async function loadRunEvents(runId: string): Promise<void> {
  const current = ++eventRequest
  runEvents.value = []
  eventError.value = ""
  try {
    const incoming = await api.agentRunEvents(runId)
    if (current !== eventRequest) return
    const bySequence = new Map(incoming.map(item => [item.data.seq, item]))
    runEvents.value = [...bySequence.values()].sort(
      (left, right) => left.data.seq - right.data.seq,
    )
    eventError.value = ""
  } catch {
    if (current !== eventRequest) return
    eventError.value = "运行事件暂时不可用，可刷新会话安全重试。"
  }
}

async function createSession(title?: string): Promise<ChatSession> {
  const created = await api.createSession(title)
  sessions.value.unshift(created)
  return created
}

async function startConversation(): Promise<void> {
  if (historyBusy.value) return
  managingHistory.value = true
  const origin = activeSessionId.value
  error.value = ""
  try {
    const created = await createSession()
    if (activeSessionId.value === origin) await router.push(`/assistant/${created.id}`)
  } catch (caught) {
    error.value = errorMessage(caught, "无法新建会话")
  } finally {
    managingHistory.value = false
  }
}

async function applyKnowledgeScope(scope: KnowledgeScopeChange): Promise<void> {
  if (selectingKnowledge.value || sending.value || managingHistory.value || progressBusy.value) return
  selectingKnowledge.value = true; error.value = ""
  try {
    const origin = activeSessionId.value
    const session = activeSession.value || await createSession()
    if (!origin && !activeSessionId.value) await router.push(`/assistant/${session.id}`)
    const saved = await api.updateSession(session.id, scope)
    const index = sessions.value.findIndex(item => item.id === saved.id)
    if (index >= 0) sessions.value[index] = saved
  } catch (caught) { error.value = errorMessage(caught, "知识库选择保存失败") }
  finally { selectingKnowledge.value = false }
}

async function nameConversation(sessionId: string, title: string): Promise<void> {
  const item = sessions.value.find(session => session.id === sessionId)
  if (item?.title !== "新的采购对话") return
  item.title = title
  try {
    const updated = await api.updateSession(sessionId, { title })
    if (item.title === title) item.title = updated.title
  } catch {
    if (item.title === title) item.title = "新的采购对话"
  }
}

async function send(): Promise<void> {
  const content = input.value.trim()
  if (!content || historyBusy.value) return
  sending.value = true
  error.value = ""
  const title = content.slice(0, 28)
  const turn = reactive({ sessionId: activeSessionId.value, content, opening: !activeSessionId.value })
  pendingTurn.value = turn
  input.value = ""
  try {
    if (turn.opening) {
      const created = await createSession(title)
      turn.sessionId = created.id
      if (!activeSessionId.value) await router.push(`/assistant/${created.id}`)
      turn.opening = false
    }
    const response = await api.sendMessage(turn.sessionId, content)
    if (activeSessionId.value === turn.sessionId) {
      const savedIds = new Set(messages.value.map(message => message.id))
      messages.value.push(...[response.user_message, response.assistant_message].filter(message => !savedIds.has(message.id)))
      void loadRunEvents(response.run_id)
    }
    void nameConversation(turn.sessionId, title)
  } catch (caught) {
    drafts[turn.sessionId] = content
    if (visiblePending.value) error.value = errorMessage(caught, "消息发送失败，请重试")
    else historyError.value = "有一条消息发送失败，返回该会话后可重试。"
  } finally {
    pendingTurn.value = null
    sending.value = false
  }
}

async function appendProgressTurn(turn: ChatTurn) {
  if (turn.assistant_message.session_id !== activeSessionId.value) return
  if (turn.source_message) updateProgressMessage(turn.source_message)
  messages.value.push(turn.user_message, turn.assistant_message)
  runEvents.value = []
  await loadRunEvents(turn.run_id)
}
function updateProgressMessage(message: ChatMessage) {
  if (message.session_id !== activeSessionId.value) return
  const index = messages.value.findIndex(row => row.id === message.id)
  if (index >= 0) messages.value[index] = message
}

async function confirmIntent(message: ChatMessage, intent: PurchaseIntent): Promise<void> {
  if (confirmingId.value) return
  const sessionId = activeSessionId.value
  confirmingId.value = message.id
  delete confirmationErrors.value[message.id]
  error.value = ""
  try {
    const result = await api.confirmIntent(message.id, intent)
    if (activeSessionId.value !== sessionId) return
    const index = messages.value.findIndex(item => item.id === message.id)
    if (index >= 0) messages.value[index] = result.message
    await purchaseProgress.refresh()
  } catch (caught) {
    if (activeSessionId.value === sessionId) confirmationErrors.value[message.id] = errorMessage(caught, "采购需求确认失败，请稍后重试")
  } finally {
    confirmingId.value = ""
  }
}

async function archiveActive(): Promise<void> {
  if (!activeSession.value || historyBusy.value) return
  const id = activeSession.value.id
  managingHistory.value = true
  try {
    await api.updateSession(id, { archived: true })
    sessions.value = sessions.value.filter(item => item.id !== id)
    selectedIds.value = selectedIds.value.filter(value => value !== id)
    messages.value = []
    await router.push("/assistant")
  } catch (caught) {
    error.value = errorMessage(caught, "会话归档失败")
  } finally { managingHistory.value = false }
}

watch(activeSessionId, (sessionId) => {
  messageRequest++
  eventRequest++
  messages.value = []; runEvents.value = []; error.value = ''; eventError.value = ''
  if (sessionId) void loadMessages(sessionId)
  else loadingMessages.value = false
}, { immediate: true })

onMounted(loadSessions)
</script>

<template>
  <div :class="['assistant-layout', { 'conversation-collapsed': historyCollapsed }]">
    <aside
      id="assistant-conversations"
      class="conversation-sidebar"
      :class="{ 'mobile-open': historyExpanded }"
      aria-label="会话列表"
    >
      <div class="conversation-sidebar-heading">
        <div>
          <p class="overline">
            CONVERSATIONS
          </p>
          <h1>采购助手</h1>
        </div>
        <button
          v-if="historyExpanded"
          class="icon-button conversation-mobile-toggle"
          type="button"
          aria-label="关闭会话记录"
          @click="historyExpanded = false"
        >
          <X :size="18" />
        </button>
        <button
          class="icon-button bordered"
          type="button"
          title="新建会话"
          aria-label="新建会话"
          :disabled="historyBusy"
          @click="startConversation"
        >
          <MessageSquarePlus :size="18" />
        </button>
      </div>
      <div
        class="conversation-manager"
        aria-label="会话记录管理"
      >
        <label class="conversation-select-all"><input
          type="checkbox"
          :checked="allSelected"
          :indeterminate="selectedIds.length > 0 && !allSelected"
          :disabled="historyBusy || !sessions.length"
          aria-label="全选会话记录"
          @change="toggleAll"
        >{{ selectedIds.length ? `已选 ${selectedIds.length} 条` : '选择会话记录' }}</label>
        <div
          class="conversation-actions"
          role="group"
          aria-label="所选会话操作"
        >
          <button
            class="icon-button"
            type="button"
            title="向前移动"
            aria-label="向前移动所选会话"
            :disabled="historyBusy || !canMoveUp"
            @click="moveSelected('UP')"
          >
            <ArrowUp :size="16" />
          </button>
          <button
            class="icon-button"
            type="button"
            title="向后移动"
            aria-label="向后移动所选会话"
            :disabled="historyBusy || !canMoveDown"
            @click="moveSelected('DOWN')"
          >
            <ArrowDown :size="16" />
          </button>
          <button
            class="icon-button"
            type="button"
            title="移动到首行"
            aria-label="移动所选会话到首行"
            :disabled="historyBusy || !canMoveUp"
            @click="moveSelected('TOP')"
          >
            <ChevronsUp :size="16" />
          </button>
          <button
            class="icon-button"
            type="button"
            title="移动到底部"
            aria-label="移动所选会话到底部"
            :disabled="historyBusy || !canMoveDown"
            @click="moveSelected('BOTTOM')"
          >
            <ChevronsDown :size="16" />
          </button>
          <button
            class="icon-button danger-icon"
            type="button"
            title="删除所选记录"
            aria-label="删除所选会话记录"
            :disabled="historyBusy || !selectedIds.length"
            @click="requestDelete"
          >
            <Trash2 :size="16" />
          </button>
        </div>
        <p
          v-if="historyError && !deleteTargets.length"
          class="conversation-history-error"
          role="alert"
        >
          {{ historyError }}
        </p>
        <p
          v-if="historyNotice"
          class="conversation-history-notice"
          role="status"
        >
          {{ historyNotice }}
        </p>
      </div>
      <div
        v-if="loadingSessions"
        class="compact-state"
      >
        正在加载...
      </div>
      <div
        v-else-if="sessions.length === 0"
        class="compact-state"
      >
        暂无会话
      </div>
      <nav
        v-else
        class="conversation-list"
        aria-label="历史会话"
      >
        <div
          v-for="session in sessions"
          :key="session.id"
          :class="['conversation-row', { 'is-active': session.id === activeSessionId, 'is-selected': selectedSet.has(session.id) }]"
        >
          <input
            type="checkbox"
            :aria-label="`选择会话：${session.title}`"
            :checked="selectedSet.has(session.id)"
            :disabled="historyBusy"
            @change="toggleSelected(session.id)"
          >
          <RouterLink
            :to="`/assistant/${session.id}`"
            @click="historyExpanded = false"
          >
            <strong>{{ session.title }}</strong><small>{{ new Date(session.updated_at).toLocaleDateString("zh-CN") }}</small>
          </RouterLink>
        </div>
      </nav>
    </aside>

    <section :class="['chat-panel', { 'chat-is-new': !chatStarted }]">
      <header class="chat-header">
        <button
          class="icon-button bordered conversation-desktop-toggle"
          type="button"
          :aria-label="historyCollapsed ? '展开会话列表' : '收起会话列表'"
          :title="historyCollapsed ? '展开会话列表' : '收起会话列表'"
          :aria-expanded="!historyCollapsed"
          aria-controls="assistant-conversations"
          @click="historyCollapsed = !historyCollapsed"
        >
          <PanelLeftOpen
            v-if="historyCollapsed"
            :size="18"
          />
          <PanelLeftClose
            v-else
            :size="18"
          />
        </button>
        <div>
          <p class="overline">
            AI PROCUREMENT ASSISTANT
          </p>
          <h2>{{ activeSession?.title || "开始新的采购需求" }}</h2>
        </div>
        <button
          class="secondary-button conversation-mobile-toggle"
          type="button"
          :aria-expanded="historyExpanded"
          @click="historyExpanded = !historyExpanded"
        >
          会话记录
        </button>
        <button
          v-if="activeSession"
          class="icon-button bordered"
          type="button"
          title="归档会话"
          aria-label="归档当前会话"
          :disabled="historyBusy"
          @click="archiveActive"
        >
          <Archive :size="18" />
        </button>
      </header>

      <div
        v-if="error"
        class="inline-error"
        role="alert"
      >
        {{ error }}
      </div>
      <div
        v-if="eventError"
        class="inline-error"
        role="status"
      >
        {{ eventError }}
      </div>

      <div
        v-if="!loadingMessages && !chatStarted"
        class="assistant-welcome"
      >
        <Bot :size="23" />
        <div><h3>您好，我是您的采购助手小采，有什么可以帮您？</h3><p>可以描述采购需求，也可以直接问“我的采购申请进度到哪了？”。</p></div>
      </div>
      <details
        class="assistant-knowledge-settings"
        :open="knowledgeExpanded"
        @toggle="knowledgeExpanded = ($event.target as HTMLDetailsElement).open"
      >
        <summary>
          {{ progressRun ? '采购资料设置（查询进度无需选择知识库）' : '采购资料设置 · 按需选择参考知识库' }}
        </summary>
        <KnowledgeScopePicker
          :session="activeSession"
          :busy="selectingKnowledge"
          :disabled="sending || progressBusy || Boolean(activeSession?.archived_at)"
          @change="applyKnowledgeScope"
        />
      </details>

      <RunEventFeed
        :events="runEvents"
        :title="progressRun ? '采购进度查询运行事件' : '需求解析运行事件'"
      />
      <p
        v-if="runEvents.length"
        class="run-scope-note"
      >
        {{ progressRun ? '以下为查询时的业务进度。如需再次查询，请发送新的查询请求。' : '此处展示本次需求解析；采购与审批进度以下方关联申请的状态为准。' }}
      </p>

      <div
        class="message-feed"
        aria-live="polite"
      >
        <div
          v-if="loadingMessages && !chatStarted"
          class="state-panel"
        >
          正在恢复会话...
        </div>
        <p
          v-else-if="!chatStarted"
          class="assistant-composer-hint"
        >
          描述品类、数量、预算和用途，或询问采购申请进度。
        </p>
        <template v-else>
          <article
            v-for="message in messages"
            :key="message.id"
            :class="['message', message.sender.toLowerCase()]"
          >
            <span class="message-avatar">
              <UserRound
                v-if="message.sender === 'USER'"
                :size="17"
              />
              <Bot
                v-else
                :size="17"
              />
            </span>
            <div class="message-body">
              <div class="message-meta">
                <strong>{{ message.sender === "USER" ? "你" : "采购助手" }}</strong>
                <time>{{ new Date(message.created_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false }) }}</time>
              </div>
              <p>{{ message.content }}</p>
              <div
                v-if="message.payload_json?.knowledge_result?.hits.length"
                class="chat-reference-results"
              >
                <small>本条回复的知识库引用</small>
                <SourceCitation
                  v-for="hit in message.payload_json.knowledge_result.hits"
                  :key="hit.chunk_id"
                  :hit="hit"
                />
              </div>
              <small v-else-if="message.payload_json?.knowledge_scope && !message.payload_json.knowledge_scope.collection_ids.length">本条未使用知识库</small>
              <IntentDraftCard
                v-if="message.sender === 'ASSISTANT' && message.payload_json?.intent"
                :message="message"
                :busy="confirmingId === message.id"
                :confirmation-error="confirmationErrors[message.id]"
                :procurement="purchaseProgress.procurements.value[message.payload_json.purchase_request_id || '']"
                :procurement-state="purchaseProgress.state.value"
                @confirm="confirmIntent(message, $event)"
              />
              <ProcurementProgressCard
                v-if="message.sender === 'ASSISTANT' && message.payload_json?.progress"
                :message="message"
                :disabled="historyBusy || Boolean(activeSession?.archived_at)"
                @turn="appendProgressTurn"
                @update="updateProgressMessage"
                @busy="progressBusy = $event"
              />
            </div>
          </article>
        </template>
        <article
          v-if="visiblePending"
          class="message user"
        >
          <span class="message-avatar"><UserRound :size="17" /></span>
          <div class="message-body">
            <div class="message-meta">
              <strong>你</strong>
            </div>
            <p>{{ visiblePending.content }}</p>
          </div>
        </article>
        <p
          v-if="visiblePending"
          class="state-panel"
          role="status"
        >
          {{ visiblePending.opening ? '正在创建会话…' : '采购助手正在处理…' }}
        </p>
      </div>

      <form
        class="composer"
        @submit.prevent="send"
      >
        <label for="assistant-input">采购需求</label>
        <div class="composer-control">
          <textarea
            id="assistant-input"
            v-model="input"
            maxlength="4000"
            rows="2"
            :readonly="sending"
            placeholder="例如：采购 10 台笔记本，每台预算 6000 元，用于研发办公"
            @keydown.ctrl.enter.prevent="send"
            @keydown.meta.enter.prevent="send"
          />
          <button
            class="send-button"
            type="submit"
            :disabled="!input.trim() || historyBusy"
            aria-label="发送消息"
          >
            <Send :size="19" />
          </button>
        </div>
        <small>{{ input.length }}/4000 · 采购信息须人工确认后创建申请</small>
      </form>
    </section>
    <ConfirmDialog
      :open="deleteTargets.length > 0"
      title="删除会话记录"
      :description="`确认删除所选 ${deleteTargets.length} 条会话记录？删除后不能继续打开这些会话。已关联的采购申请和审批记录保留。${historyError ? `\n${historyError}` : ''}`"
      confirm-label="删除所选记录"
      :busy="managingHistory"
      @cancel="!managingHistory && (deleteTargets = [])"
      @confirm="deleteSelected"
    />
  </div>
</template>

<style scoped>
.assistant-knowledge-settings { flex-shrink: 0; }
.assistant-knowledge-settings > summary { margin: 16px 24px; color: var(--text-secondary); font-size: 13px; cursor: pointer; }
</style>
