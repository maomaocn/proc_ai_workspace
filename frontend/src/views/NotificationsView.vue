<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { Bell, Inbox, RefreshCw, ArrowUpRight } from '@lucide/vue'
import { useRouter } from 'vue-router'
import { api, ApiError } from '../api/client'
import type { InAppNotification } from '../api/types'
import { notifyNotificationsChanged } from '../notifications'

const router = useRouter()
const items = ref<InAppNotification[]>([]), page = ref(1), total = ref(0)
const unreadOnly = ref(false), loading = ref(false), busy = ref(''), error = ref('')
let generation = 0
function opensPurchase(item: InAppNotification) {
  return item.kind === 'APPROVAL_RESULT' || item.kind === 'PROCUREMENT_HANDOFF'
}
async function load() {
  const current = ++generation; loading.value = true; error.value = ''
  try {
    const result = await api.notifications(page.value, unreadOnly.value)
    if (current === generation) { items.value = result.items; total.value = result.total }
  } catch (caught) { if (current === generation) error.value = caught instanceof ApiError ? caught.message : '站内信读取失败，请重试。' }
  finally { if (current === generation) loading.value = false }
}
async function read(item: InAppNotification, open = false) {
  if (busy.value) return
  busy.value = item.id; error.value = ''
  try {
    const updated = await api.readNotification(item.id)
    notifyNotificationsChanged()
    items.value = items.value.map(row => row.id === updated.id ? updated : row)
    if (open) await router.push(opensPurchase(item)
      ? `/procurements/${item.request_id}` : `/approvals/${item.task_id}`)
    else if (unreadOnly.value) await load()
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '操作失败，请重试。' }
  finally { busy.value = '' }
}
watch(unreadOnly, () => { page.value = 1; void load() })
onMounted(load)
</script>

<template>
  <div class="business-page notifications-page">
    <header class="business-header">
      <div>
        <p class="overline">
          INBOX
        </p><h1>站内信</h1><p>查看审批待办、审批结果和采购交接通知。</p>
      </div>
      <button
        class="secondary-button"
        :disabled="loading"
        @click="load"
      >
        <RefreshCw
          :size="15"
          :class="{ spinning: loading }"
        />刷新
      </button>
    </header>
    <div class="inbox-toolbar">
      <div class="inbox-heading">
        <Bell :size="16" /><strong>{{ unreadOnly ? '未读消息' : '全部消息' }}</strong><span>{{ total }}</span>
      </div>
      <label class="choice-control"><input
        v-model="unreadOnly"
        type="checkbox"
      ><span>只看未读</span></label>
    </div>
    <p
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p>
    <p
      v-if="loading"
      class="business-state"
    >
      正在读取站内信…
    </p>
    <section
      v-else-if="!items.length"
      class="inbox-empty"
    >
      <span class="inbox-empty-icon"><Inbox
        :size="26"
        :stroke-width="1.5"
      /></span>
      <h2>{{ unreadOnly ? '未读消息已全部处理' : '暂无站内信' }}</h2>
      <p>{{ unreadOnly ? '新的审批提醒和审批结果会出现在这里。' : '收到采购审批提醒或审批结果后，你可以在这里查看并跟进。' }}</p>
    </section>
    <article
      v-for="item in loading ? [] : items"
      :key="item.id"
      class="notification-card"
    >
      <div class="notification-meta">
        <span
          class="status-badge"
          :class="item.read_at ? 'muted' : 'unread'"
        >{{ item.read_at ? '已读' : '未读' }}</span><time>{{ new Date(item.created_at).toLocaleString('zh-CN') }}</time>
      </div>
      <h2>{{ item.title }}</h2><p>{{ item.content }}</p>
      <div class="notification-actions">
        <button
          class="primary-button"
          :disabled="Boolean(busy)"
          @click="read(item, true)"
        >
          {{ opensPurchase(item) ? '查看采购申请' : '查看审批任务' }} <ArrowUpRight :size="15" />
        </button>
        <button
          v-if="!item.read_at"
          class="secondary-button"
          :disabled="Boolean(busy)"
          @click="read(item)"
        >
          标为已读
        </button>
      </div>
    </article>
    <footer class="pagination-bar">
      <span>共 {{ total }} 条 · 第 {{ page }} 页</span>
      <div class="pagination-actions">
        <button
          class="secondary-button"
          :disabled="loading || page <= 1"
          @click="page--; load()"
        >
          上一页
        </button>
        <button
          class="secondary-button"
          :disabled="loading || page * 20 >= total"
          @click="page++; load()"
        >
          下一页
        </button>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.inbox-toolbar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 1rem; margin-bottom: 1rem; }
.inbox-heading { display: flex; align-items: center; gap: .625rem; font-size: .8125rem; }
.inbox-heading > svg { color: var(--text-secondary); }
.inbox-heading > span { min-width: 1.5rem; padding: .125rem .4rem; border-radius: .375rem; background: #e5ecef; color: var(--text-secondary); font-size: .6875rem; text-align: center; }
.choice-control { display: inline-flex; align-items: center; min-height: 2.75rem; gap: .625rem; font-size: .8125rem; color: var(--text-secondary); cursor: pointer; }
.inbox-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 20rem; padding: 2rem 1.5rem; border: 1px solid var(--border-subtle); border-radius: .75rem; background: #fff; text-align: center; }
.inbox-empty-icon { display: grid; place-items: center; width: 3.5rem; height: 3.5rem; margin-bottom: 1.125rem; border-radius: 1rem; color: #7c9b96; background: #eef5f3; }
.inbox-empty h2 { margin: 0 0 .5rem; font-size: 1rem; font-weight: 600; }
.inbox-empty p { max-width: 26rem; margin: 0; color: var(--text-secondary); font-size: .8125rem; line-height: 1.8; }
.notification-card { background: white; padding: 1.5rem; border: 1px solid var(--border-subtle); border-radius: .75rem; margin-top: 1rem; }
.notification-card h2 { font-size: 1rem; margin: 1rem 0 .625rem; }
.notification-card p { margin-bottom: 0; color: var(--text-secondary); font-size: .8125rem; line-height: 1.9; overflow-wrap: anywhere; }
.notification-meta { display: flex; align-items: center; flex-wrap: wrap; gap: .75rem; }
.notification-meta time { margin-left: auto; color: #8a969e; font-size: .6875rem; }
.notification-meta .status-badge.unread { color: #c4323b; background: #fff0f1; }
.notification-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: .75rem; margin-top: 1.25rem; padding-top: 1.25rem; border-top: 1px solid var(--border-subtle); }
</style>
