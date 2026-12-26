<script setup lang="ts">
import { ArrowRight, Eye, EyeOff, LockKeyhole } from "@lucide/vue"
import { ref, watch } from "vue"
import { useRoute, useRouter } from "vue-router"

import { ApiError } from "../api/client"
import { auth } from "../auth/store"
import { rememberedUsername, rememberUsername } from '../auth/session'

const username = ref(rememberedUsername())
const remember = ref(Boolean(username.value))
const password = ref("")
const passwordVisible = ref(false)
const error = ref("")
const route = useRoute()
const router = useRouter()
watch(remember, value => { if (!value) rememberUsername(null) })

async function submit(): Promise<void> {
  error.value = ""
  try {
    await auth.login(username.value.trim(), password.value, remember.value)
    const redirect = typeof route.query.redirect === "string" && route.query.redirect.startsWith("/")
      && !route.query.redirect.startsWith("//")
      ? route.query.redirect
      : "/"
    await router.replace(redirect)
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "暂时无法登录，请稍后重试"
  }
}
</script>

<template>
  <main class="login-page">
    <section
      class="login-brand-panel"
      aria-label="Enterprise AI Agent Hub"
    >
      <div class="login-brand">
        <span class="brand-symbol large">EA</span>
        <span>
          <small>ENTERPRISE OPERATIONS</small>
          <strong>Enterprise AI Agent Hub</strong>
        </span>
      </div>
      <div class="login-statement">
        <p class="overline">
          SECURE WORKSPACE
        </p>
        <h1>让采购需求从一句话开始。</h1>
        <p>使用企业身份进入工作台，AI 只整理需求，业务确认始终由你完成。</p>
      </div>
      <p class="environment-label">
        企业采购 · AI 协同工作台
      </p>
    </section>

    <section class="login-form-panel">
      <form
        class="login-form"
        @submit.prevent="submit"
      >
        <div class="form-heading">
          <LockKeyhole :size="22" />
          <div>
            <p class="overline">
              ACCOUNT ACCESS
            </p>
            <h2>登录工作台</h2>
          </div>
        </div>
        <label>
          <span>用户名</span>
          <input
            v-model="username"
            autocomplete="username"
            required
            maxlength="64"
          >
        </label>
        <div class="login-password-field">
          <label for="login-password"><span>密码</span></label>
          <div class="password-input-control">
            <input
              id="login-password"
              v-model="password"
              autocomplete="current-password"
              required
              minlength="8"
              :type="passwordVisible ? 'text' : 'password'"
            >
            <button
              class="password-visibility-button"
              type="button"
              aria-controls="login-password"
              :aria-label="passwordVisible ? '隐藏密码' : '显示密码'"
              :title="passwordVisible ? '隐藏密码' : '显示密码'"
              :aria-pressed="passwordVisible"
              @click="passwordVisible = !passwordVisible"
            >
              <EyeOff
                v-if="passwordVisible"
                :size="19"
                aria-hidden="true"
              />
              <Eye
                v-else
                :size="19"
                aria-hidden="true"
              />
            </button>
          </div>
        </div>
        <div class="login-options">
          <label class="login-remember"><input
            v-model="remember"
            type="checkbox"
            :disabled="auth.state.loading"
          >记住账号密码</label>
          <RouterLink
            to="/forgot-password"
            class="login-recovery-link"
          >
            忘记密码？
          </RouterLink>
        </div>
        <small class="login-remember-help">勾选后在此设备记住账号并保持登录，最长30天。</small>
        <p
          v-if="error"
          class="form-error"
          role="alert"
        >
          {{ error }}
        </p>
        <button
          class="primary-button login-submit"
          type="submit"
          :disabled="auth.state.loading"
        >
          {{ auth.state.loading ? "正在登录" : "登录" }}
          <ArrowRight :size="18" />
        </button>
        <p class="demo-note">
          本地演示账号由 seed 命令创建，凭据见项目 README。
        </p>
      </form>
    </section>
  </main>
</template>
