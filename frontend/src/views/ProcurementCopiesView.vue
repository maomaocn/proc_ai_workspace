<script setup lang="ts">
import { MailCheck, Mail, RefreshCw } from '@lucide/vue'
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { apiRequest, ApiError } from '../api/client'
import type { Page } from '../api/types'
import MoneyDisplay from '../components/MoneyDisplay.vue'

interface Copy { id: string; request_id: string; title: string; requester_name: string; total_budget: string; status: string; created_at: string; read_at: string | null }
const items = ref<Copy[]>([]), total = ref(0), page = ref(1), unreadOnly = ref(false), loading = ref(true), busy = ref(''), error = ref('')
const router = useRouter()
let generation = 0
async function load() {
  const current = ++generation; loading.value = true; error.value = ''
  try {
    const result = await apiRequest<Page<Copy>>(`/procurement-copies?page=${page.value}&page_size=10&unread_only=${unreadOnly.value}`)
    if (current === generation) { items.value = result.items; total.value = result.total }
  } catch (caught) { if (current === generation) error.value = caught instanceof ApiError ? caught.message : '抄送记录读取失败，请重试。' }
  finally { if (current === generation) loading.value = false }
}
async function open(copy: Copy) {
  if (busy.value) return
  busy.value = copy.id; error.value = ''
  try {
    await apiRequest(`/procurement-copies/${copy.id}/read`, { method: 'POST' })
    await router.push(`/procurements/${copy.request_id}`)
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '暂时无法打开，请重试。' }
  finally { busy.value = '' }
}
watch(unreadOnly, () => { page.value = 1; void load() })
onMounted(load)
</script>

<template>
  <div class="business-page">
    <header class="business-header">
      <div>
        <p class="overline">
          PROCUREMENT HANDOFF
        </p><h1>抄送我的</h1><p>财务完成最后一级审批后，系统将已批准申请抄送给采购部有接收权限的人员。抄送供知悉与后续采购使用。</p>
      </div>
      <button
        class="secondary-button"
        :disabled="loading"
        @click="load"
      >
        <RefreshCw :size="16" />刷新
      </button>
    </header>
    <label class="access-check"><input
      v-model="unreadOnly"
      type="checkbox"
    >只看未读</label>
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
      正在读取抄送记录…
    </p>
    <p
      v-else-if="!items.length"
      class="business-state"
    >
      {{ unreadOnly ? '没有未读抄送。' : '暂无抄送；审批完成后会出现在这里。' }}
    </p>
    <div
      v-else
      class="business-table-wrap"
    >
      <table class="business-table">
        <thead><tr><th>采购申请</th><th>申请人</th><th>预算</th><th>抄送时间</th><th>阅读状态</th><th>操作</th></tr></thead>
        <tbody>
          <tr
            v-for="copy in items"
            :key="copy.id"
          >
            <td><strong>{{ copy.title }}</strong></td><td>{{ copy.requester_name }}</td><td><MoneyDisplay :value="copy.total_budget" /></td><td>{{ new Date(copy.created_at).toLocaleString('zh-CN') }}</td><td>
              <span
                class="status-badge"
                :class="copy.read_at ? '' : 'approved'"
              ><component
                :is="copy.read_at ? MailCheck : Mail"
                :size="14"
              />{{ copy.read_at ? '已读' : '未读' }}</span>
            </td><td>
              <button
                class="text-button"
                :disabled="Boolean(busy)"
                @click="open(copy)"
              >
                {{ busy === copy.id ? '正在打开…' : '查看申请与报告' }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <footer class="pagination-bar">
      <span>共 {{ total }} 条 · 第 {{ page }} 页</span><div class="pagination-actions">
        <button
          class="secondary-button"
          :disabled="loading || page <= 1"
          @click="page--; load()"
        >
          上一页
        </button><button
          class="secondary-button"
          :disabled="loading || page * 10 >= total"
          @click="page++; load()"
        >
          下一页
        </button>
      </div>
    </footer>
  </div>
</template>
