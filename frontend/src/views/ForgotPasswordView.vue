<script setup lang="ts">
import { ref } from 'vue'
import { ArrowLeft, KeyRound, ShieldCheck } from '@lucide/vue'
import { api, ApiError } from '../api/client'
import { auth } from '../auth/store'
import { rememberedUsername } from '../auth/session'

const username = ref(rememberedUsername())
const mode = ref<'request' | 'reset'>('request')
const resetCode = ref('')
const newPassword = ref('')
const confirmation = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')
const completed = ref(false)
async function submit() {
  if (busy.value) return
  error.value = ''; notice.value = ''
  if (mode.value === 'reset' && newPassword.value !== confirmation.value) {
    error.value = '两次输入的新密码不一致'; return
  }
  busy.value = true
  try {
    if (mode.value === 'request') {
      const response = await api.requestPasswordReset(username.value.trim())
      notice.value = response.message
    } else {
      const response = await api.resetPassword(username.value.trim(), resetCode.value.trim(), newPassword.value)
      auth.clearSession()
      notice.value = response.message; completed.value = true
      resetCode.value = ''; newPassword.value = ''; confirmation.value = ''
    }
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '操作暂未完成，请稍后重试' }
  finally { busy.value = false }
}
function switchMode(value: 'request' | 'reset') { mode.value = value; error.value = ''; notice.value = '' }
</script>

<template>
  <main class="recovery-page">
    <section class="login-form recovery-form">
      <RouterLink
        to="/login"
        class="back-link"
      >
        <ArrowLeft :size="16" />返回登录
      </RouterLink>
      <div class="form-heading">
        <KeyRound :size="23" /><div>
          <p class="overline">
            ACCOUNT RECOVERY
          </p><h1>找回登录密码</h1>
        </div>
      </div>
      <p class="recovery-help">
        企业账号由管理员核验身份后签发一次性重置码。申请不会修改密码，现有密码仍可正常登录。
      </p>
      <div
        v-if="completed"
        class="recovery-completed"
        role="status"
      >
        <ShieldCheck :size="28" /><p>{{ notice }}</p><RouterLink
          to="/login"
          class="primary-button"
        >
          返回登录
        </RouterLink>
      </div>
      <template v-else>
        <nav
          class="recovery-tabs"
          aria-label="密码找回步骤"
        >
          <button
            type="button"
            :class="{ active: mode === 'request' }"
            :disabled="busy"
            @click="switchMode('request')"
          >
            提交找回申请
          </button><button
            type="button"
            :class="{ active: mode === 'reset' }"
            :disabled="busy"
            @click="switchMode('reset')"
          >
            已有重置码
          </button>
        </nav>
        <p
          v-if="notice"
          class="recovery-notice"
          role="status"
        >
          {{ notice }}
        </p>
        <p
          v-if="error"
          class="form-error"
          role="alert"
        >
          {{ error }}
        </p>
        <form
          class="recovery-fields"
          @submit.prevent="submit"
        >
          <label>用户名<input
            v-model="username"
            autocomplete="username"
            maxlength="64"
            required
            :disabled="busy"
          ></label>
          <template v-if="mode === 'reset'">
            <label>一次性重置码<input
              v-model="resetCode"
              autocomplete="one-time-code"
              maxlength="128"
              required
              :disabled="busy"
              spellcheck="false"
            ></label>
            <label>新密码<input
              v-model="newPassword"
              type="password"
              autocomplete="new-password"
              minlength="12"
              maxlength="128"
              required
              :disabled="busy"
            ></label>
            <label>再次输入新密码<input
              v-model="confirmation"
              type="password"
              autocomplete="new-password"
              minlength="12"
              maxlength="128"
              required
              :disabled="busy"
            ></label>
            <small class="recovery-help">新密码至少12个字符。重置码15分钟内有效，使用一次后失效；重置成功后需重新登录。</small>
          </template>
          <button
            class="primary-button login-submit"
            type="submit"
            :disabled="busy || !username.trim()"
          >
            {{ busy ? '正在处理…' : mode === 'request' ? '提交找回申请' : '设置新密码' }}
          </button>
        </form>
      </template>
    </section>
  </main>
</template>
