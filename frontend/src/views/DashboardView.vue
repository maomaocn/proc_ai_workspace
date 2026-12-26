<script setup lang="ts">
import { displayRole } from "../ui/labels"
import { ArrowRight, MessageSquarePlus, ShieldCheck, Sparkles, FileText, BookOpen, MessagesSquare, Building2, ClipboardCheck } from "@lucide/vue"
import { computed, onMounted, ref } from "vue"

import { api, ApiError } from "../api/client"
import type { ChatSession } from "../api/types"
import { auth } from "../auth/store"

const sessions = ref<ChatSession[]>([])
const pendingApprovals = ref(0)
const loading = ref(true)
const error = ref("")
const sessionTotal = ref(0)

async function load(): Promise<void> {
  loading.value = true
  error.value = ""
  try {
    const [sessionPage, approvalPage] = await Promise.all([
      api.sessions(),
      auth.user.value?.roles.includes("APPROVER")
        ? api.approvalTasks("pending")
        : Promise.resolve(null),
    ])
    sessions.value = sessionPage.items.slice(0, 4)
    sessionTotal.value = sessionPage.total
    pendingApprovals.value = approvalPage?.total || 0
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "无法读取工作台数据"
  } finally {
    loading.value = false
  }
}

onMounted(load)

const canApprove = computed(() => auth.user.value?.roles.includes("APPROVER"))
</script>

<template>
  <div class="page dashboard-page">
    <header class="page-header dashboard-header">
      <div>
        <p class="overline">
          WORKSPACE
        </p>
        <h1>你好，{{ auth.user.value?.username }}</h1>
        <p>集中管理采购需求、审批进度与企业资料，开始今天的协同工作。</p>
      </div>
      <RouterLink
        class="primary-button"
        to="/assistant"
      >
        <MessageSquarePlus :size="18" />
        发起采购对话
      </RouterLink>
    </header>

    <section
      class="dashboard-metrics"
      aria-label="工作概览"
    >
      <article class="dashboard-metric">
        <span class="metric-icon"><MessagesSquare :size="19" /></span><div><span>采购对话</span><strong>{{ loading ? '—' : sessionTotal }}</strong></div><small>持续跟进每一次需求</small>
      </article>
      <article
        v-if="canApprove"
        class="dashboard-metric"
      >
        <span class="metric-icon"><ClipboardCheck :size="19" /></span><div><span>待我审批</span><strong>{{ loading ? '—' : pendingApprovals }}</strong></div><RouterLink to="/approvals">
          前往处理 <ArrowRight :size="13" />
        </RouterLink>
      </article>
      <article
        v-else
        class="dashboard-metric"
      >
        <span class="metric-icon"><FileText :size="19" /></span><div><span>采购申请</span><strong class="metric-label">我的采购</strong></div><RouterLink to="/procurements">
          查看申请进度 <ArrowRight :size="13" />
        </RouterLink>
      </article>
      <article class="dashboard-metric">
        <span class="metric-icon"><Building2 :size="19" /></span><div><span>当前部门</span><strong class="metric-label">{{ auth.user.value?.department.name }}</strong></div><small>企业身份 · 安全协作</small>
      </article>
    </section>

    <section
      class="workspace-band"
      aria-labelledby="workspace-summary"
    >
      <div>
        <p class="overline">
          CONNECTED PROCUREMENT
        </p>
        <h2 id="workspace-summary">
          让每一笔采购，都有清晰的下一步。
        </h2>
        <p>从一句需求开始，整理采购方案、核对预算、跟进审批；重要操作由你确认。</p>
        <div class="dashboard-flow">
          <span>需求整理</span><ArrowRight :size="12" /><span>方案比选</span><ArrowRight :size="12" /><span>审批协同</span><ArrowRight :size="12" /><span>采购执行</span>
        </div>
      </div>
      <div class="identity-summary">
        <span><ShieldCheck :size="18" />{{ auth.user.value?.department.name }}</span>
        <div class="role-list">
          <span
            v-for="role in auth.user.value?.roles"
            :key="role"
            class="role-chip"
          >{{ displayRole(role) }}</span>
        </div>
      </div>
    </section>

    <div class="dashboard-content-grid">
      <section
        class="recent-section"
        aria-labelledby="recent-heading"
      >
        <div class="section-title-row">
          <div>
            <p class="overline">
              RECENT SESSIONS
            </p>
            <h2 id="recent-heading">
              最近会话
            </h2>
          </div>
          <RouterLink
            class="text-link"
            to="/assistant"
          >
            全部会话 <ArrowRight :size="15" />
          </RouterLink>
        </div>

        <div
          v-if="loading"
          class="state-panel"
        >
          正在读取会话...
        </div>
        <div
          v-else-if="error"
          class="state-panel error-state"
        >
          <p>{{ error }}</p>
          <button
            class="secondary-button"
            type="button"
            @click="load"
          >
            重新加载
          </button>
        </div>
        <div
          v-else-if="sessions.length === 0"
          class="state-panel empty-state"
        >
          <Sparkles :size="22" />
          <p>还没有采购对话。</p>
          <RouterLink
            class="text-link"
            to="/assistant"
          >
            创建第一条会话
          </RouterLink>
        </div>
        <div
          v-else
          class="session-table"
          role="list"
        >
          <RouterLink
            v-for="session in sessions"
            :key="session.id"
            class="session-table-row"
            :to="`/assistant/${session.id}`"
            role="listitem"
          >
            <span>
              <strong>{{ session.title }}</strong>
              <small>{{ new Date(session.updated_at).toLocaleString("zh-CN", { hour12: false }) }}</small>
            </span>
            <ArrowRight :size="17" />
          </RouterLink>
        </div>
      </section>
      <section
        class="dashboard-shortcuts"
        aria-labelledby="shortcut-heading"
      >
        <div class="section-title-row">
          <div>
            <p class="overline">
              QUICK ACCESS
            </p><h2 id="shortcut-heading">
              常用入口
            </h2>
          </div>
        </div>
        <div class="shortcut-list">
          <RouterLink to="/assistant">
            <span class="shortcut-icon"><MessageSquarePlus :size="19" /></span><span><strong>AI 采购助手</strong><small>描述需求，或询问申请进度</small></span><ArrowRight :size="15" />
          </RouterLink>
          <RouterLink to="/procurements">
            <span class="shortcut-icon"><FileText :size="19" /></span><span><strong>采购申请</strong><small>管理申请，跟进每个审批环节</small></span><ArrowRight :size="15" />
          </RouterLink>
          <RouterLink to="/knowledge">
            <span class="shortcut-icon"><BookOpen :size="19" /></span><span><strong>企业知识库</strong><small>查阅采购制度与业务资料</small></span><ArrowRight :size="15" />
          </RouterLink>
        </div>
      </section>
    </div>
  </div>
</template>
