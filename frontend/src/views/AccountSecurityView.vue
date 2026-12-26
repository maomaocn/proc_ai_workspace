<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { KeyRound, ShieldCheck, Users } from '@lucide/vue'
import { api, ApiError } from '../api/client'
import { auth } from '../auth/store'
import type { PasswordResetRequest, User } from '../api/types'

const users = ref<User[]>([])
const requests = ref<PasswordResetRequest[]>([])
const error = ref('')
const notice = ref('')
const busy = ref('')
const loading = ref(true)
const reviewId = ref('')
const verified = ref(false)
const comment = ref('')
const issued = ref<{ code: string; username: string; expires: string } | null>(null)
const administrative = (user: User) => user.roles.includes('ADMIN') || user.roles.includes('SUPER_ADMIN')
const reviewable = (request: PasswordResetRequest) => request.status === 'PENDING' && request.user_id !== auth.user.value?.id && Date.parse(request.expires_at) > Date.now()
function statusLabel(request: PasswordResetRequest) {
  if (['PENDING', 'ISSUED'].includes(request.status) && Date.parse(request.expires_at) <= Date.now()) return '已过期'
  return ({ PENDING: '待核验', ISSUED: '待用户重置', USED: '已完成', REJECTED: '已驳回', EXPIRED: '已过期', LOCKED: '重置码已锁定', CANCELLED: '已失效' } as Record<string, string>)[request.status] || request.status
}
async function load() {
  loading.value = true; error.value = ''
  try {
    const [first, recovery] = await Promise.all([api.users(), api.passwordResetRequests()])
    const all = [...first.items]
    for (let page = 2; all.length < first.total; page++) {
      const next = await api.users(page); if (!next.items.length) break; all.push(...next.items)
    }
    users.value = all; requests.value = recovery
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '账号安全信息读取失败' }
  finally { loading.value = false }
}
async function grant(user: User, event: Event) {
  const input = event.target as HTMLInputElement
  const desired = input.checked
  const previous = Boolean(user.can_manage_knowledge_categories)
  if (busy.value) { input.checked = previous; return }
  user.can_manage_knowledge_categories = desired
  busy.value = user.id; error.value = ''; notice.value = ''
  try {
    const saved = await api.setCategoryPermission(user.id, desired)
    users.value = users.value.map(row => row.id === saved.id ? saved : row)
    notice.value = `${saved.username} 的公共分类管理权限已${desired ? '授权' : '撤销'}。对方刷新页面后即可更新入口。`
  } catch (caught) {
    user.can_manage_knowledge_categories = previous
    input.checked = previous
    error.value = caught instanceof ApiError ? caught.message : '授权更新失败'
  }
  finally { busy.value = '' }
}
async function decide(request: PasswordResetRequest, action: 'ISSUE' | 'REJECT') {
  if (busy.value || comment.value.trim().length < 2 || (action === 'ISSUE' && !verified.value)) return
  busy.value = request.id; error.value = ''; issued.value = null
  try {
    const response = await api.decidePasswordReset(request.id, action, verified.value, comment.value.trim())
    if (response.reset_code) issued.value = { code: response.reset_code, username: request.username, expires: response.request.expires_at }
    reviewId.value = ''; comment.value = ''; verified.value = false
    await load()
    notice.value = action === 'ISSUE' ? '重置码仅在此显示一次，请通过已核验的独立渠道交给账号本人。' : '已驳回密码找回申请。'
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '核验处理失败' }
  finally { busy.value = '' }
}
onMounted(load)
</script>

<template>
  <div class="account-security-page">
    <header class="page-header">
      <div>
        <p class="overline">
          ACCOUNT & ACCESS
        </p><h1>账号与安全</h1><p>处理密码找回申请，指定可以维护公共分类的人员。</p>
      </div><button
        class="secondary-button"
        type="button"
        :disabled="loading || Boolean(busy)"
        @click="load"
      >
        刷新
      </button>
    </header>
    <p
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p><p
      v-if="notice"
      class="inline-success"
      role="status"
    >
      {{ notice }}
    </p>
    <section
      v-if="issued"
      class="reset-code-result"
      aria-label="一次性重置码"
    >
      <KeyRound :size="22" /><h2>{{ issued.username }} 的一次性重置码</h2><code>{{ issued.code }}</code><p>有效期至 {{ new Date(issued.expires).toLocaleString('zh-CN') }}。仅交给已核验身份的本人，不能用于其他账号。</p><button
        class="secondary-button"
        type="button"
        @click="issued = null"
      >
        我已记录，隐藏重置码
      </button>
    </section>
    <section class="account-security-section">
      <div class="panel-heading">
        <h2><ShieldCheck :size="20" />密码找回申请</h2><span>{{ requests.length }} 条</span>
      </div>
      <p class="recovery-help">
        请通过既有联系方式或当面核验身份。仅凭提交的用户名，不能签发重置码；自己的申请须交给另一位管理员。
      </p>
      <p v-if="loading">
        正在读取…
      </p><p
        v-else-if="!requests.length"
        class="panel-placeholder"
      >
        暂无密码找回申请。
      </p>
      <article
        v-for="request in requests"
        :key="request.id"
        class="publication-request"
      >
        <header><h3>{{ request.username }}</h3><span class="permission-badge">{{ statusLabel(request) }}</span></header><p>申请时间：{{ new Date(request.created_at).toLocaleString('zh-CN') }}</p><p v-if="request.review_comment">
          核验意见：{{ request.review_comment }}
        </p>
        <button
          v-if="reviewable(request)"
          class="secondary-button"
          type="button"
          :disabled="Boolean(busy)"
          @click="reviewId = request.id; verified = false; comment = ''"
        >
          核验申请
        </button>
        <form
          v-if="reviewId === request.id"
          class="publication-review"
          @submit.prevent="decide(request, 'ISSUE')"
        >
          <label>核验意见<textarea
            v-model="comment"
            required
            minlength="2"
            maxlength="1000"
          /></label><label class="checkbox-label"><input
            v-model="verified"
            type="checkbox"
          >已通过独立渠道核验本人身份，重置码将仅交给本人</label><div class="library-toolbar-actions">
            <button
              class="primary-button"
              type="submit"
              :disabled="Boolean(busy) || !verified || comment.trim().length < 2"
            >
              签发一次性重置码
            </button><button
              class="secondary-button"
              type="button"
              :disabled="Boolean(busy) || comment.trim().length < 2"
              @click="decide(request, 'REJECT')"
            >
              驳回申请
            </button>
          </div>
        </form>
      </article>
    </section>
    <section class="account-security-section">
      <div class="panel-heading">
        <h2><Users :size="20" />公共分类管理人员</h2>
      </div><p class="recovery-help">
        公共分类由管理员、超级管理员或指定人员维护。每个人都可以自行新增、修改自己的个人分类，无需此处授权。
      </p>
      <div class="account-permission-list">
        <label
          v-for="user in users"
          :key="user.id"
          class="account-permission-row"
        ><span><strong>{{ user.username }}</strong><small>{{ user.department.name }} · {{ user.roles.join(' / ') }}</small></span><span>{{ administrative(user) ? '角色自带权限' : '允许新增、修改公共分类' }}<input
          type="checkbox"
          :aria-label="`${user.username} 的分类管理权限`"
          :checked="administrative(user) || Boolean(user.can_manage_knowledge_categories)"
          :disabled="administrative(user) || !user.is_active || Boolean(busy)"
          @change="grant(user, $event)"
        ></span></label>
      </div>
    </section>
  </div>
</template>
