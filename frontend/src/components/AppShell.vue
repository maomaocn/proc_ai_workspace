<script setup lang="ts">
import {
  BookOpen,
  Boxes,
  Activity,
  ClipboardCheck,
  FileText,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  MessageSquareText,
  Store,
  Workflow,
  Wrench,
  X,
  ShieldCheck,
  Users,
  KeyRound,
  Bell,
  ChevronRight,
  PanelLeftClose,
  PanelLeftOpen,
} from "@lucide/vue"
import { computed, onMounted, onUnmounted, ref } from "vue"
import { useRouter } from "vue-router"

import { auth } from "../auth/store"
import { routePermissions } from "../auth/routePermissions"
import { useLayoutPreference } from '../composables/useLayoutPreference'
import { useUnreadNotifications } from '../composables/useUnreadNotifications'

const router = useRouter()
const navigationOpen = ref(false)
const navigationCollapsed = useLayoutPreference('eah.layout.navigationCollapsed')
const { unreadCount } = useUnreadNotifications(() => auth.user.value?.id)
const pageLabel = computed(() => {
  const current = router.currentRoute.value
  const menu = auth.state?.menus?.find(row => row.path === current.path)
  if (menu) return menu.name
  const names: Record<string, string> = {
    dashboard: '工作台', assistant: 'AI 采购助手', notifications: '站内信',
    'procurement-new': '新建采购申请', 'procurement-detail': '采购申请详情',
    'knowledge-document': '知识文档', 'approval-detail': '审批详情',
    'agent-run-detail': 'Agent 运行详情', 'workflow-run-detail': '工作流详情',
  }
  return names[String(current.name)] || '企业工作台'
})
const workspaceLabel = import.meta.env.VITE_WORKSPACE_LABEL || ''
const signOutError = ref('')
const signingOut = ref(false)
const icons = { dashboard: LayoutDashboard, assistant: MessageSquareText, knowledge: BookOpen, procurements: FileText, 'procurement-copies': FileText, inventory: Boxes, approvals: ClipboardCheck, suppliers: Store, 'approval-rules': ListChecks, 'account-security': ShieldCheck, 'workflow-runs': Workflow, 'agent-runs': Activity, 'mcp-tools': Wrench, 'access-users': Users, 'access-create': Users, 'access-roles': KeyRound, 'access-permissions': KeyRound, 'access-groups': Users, 'access-menus': Menu, 'access-delegation': ShieldCheck, 'my-access': KeyRound }
const navigation = computed(() => {
  const rows = auth.state?.menus || []
  const result: { menu: typeof rows[number]; depth: number }[] = []
  function visit(parent: string | null, depth: number) {
    for (const row of rows.filter(x => (x.parent_id || null) === parent)) { result.push({ menu: row, depth }); visit(row.id, depth + 1) }
  }
  visit(null, 0); return result
})
function isActivePath(path: string | null | undefined) {
  if (!path) return false
  const current = router.currentRoute.value.path || '/'
  return current === path || (path !== '/' && current.startsWith(`${path}/`))
}

let refreshingAccess = false
async function permissionsChanged() {
  if (refreshingAccess) return
  refreshingAccess = true
  try {
    await auth.refreshAccess()
    const current = router.currentRoute.value
    const required = routePermissions(current.name, current.meta.permission, auth.state.routePermissions)
    if (!required.every(code => auth.can(code))) await router.replace({ name: 'forbidden' })
  }
  catch { /* Keep the explicit access error visible. */ }
  finally { refreshingAccess = false }
}
function sessionInvalid() { auth.clearSession(); void router.replace({ name: 'login' }) }
onMounted(() => { window.addEventListener('access-permissions-changed', permissionsChanged); window.addEventListener('access-session-invalid', sessionInvalid) })
onUnmounted(() => { window.removeEventListener('access-permissions-changed', permissionsChanged); window.removeEventListener('access-session-invalid', sessionInvalid) })

async function signOut(): Promise<void> {
  if (signingOut.value) return
  signingOut.value = true
  signOutError.value = ''
  try { await auth.logout(); await router.replace({ name: "login" }) }
  catch { signOutError.value = '退出尚未完成，请检查网络后重试。' }
  finally { signingOut.value = false }
}
</script>

<template>
  <div :class="['app-frame', { 'navigation-collapsed': navigationCollapsed }]">
    <a
      class="skip-link"
      href="#workspace-main"
    >跳转到主要内容</a>
    <header class="workspace-header">
      <button
        class="icon-button desktop-sidebar-toggle"
        type="button"
        :aria-label="navigationCollapsed ? '展开主导航' : '收起主导航'"
        :title="navigationCollapsed ? '展开主导航' : '收起主导航'"
        :aria-expanded="!navigationCollapsed"
        aria-controls="workspace-sidebar"
        @click="navigationCollapsed = !navigationCollapsed"
      >
        <PanelLeftOpen
          v-if="navigationCollapsed"
          :size="19"
        />
        <PanelLeftClose
          v-else
          :size="19"
        />
      </button>
      <div class="workspace-navigation">
        <RouterLink
          class="mobile-brand"
          to="/"
        >
          <span class="brand-symbol">EA</span>
          <strong>Agent Hub</strong>
        </RouterLink>
        <button
          class="icon-button"
          type="button"
          :aria-label="navigationOpen ? '关闭导航' : '打开导航'"
          :aria-expanded="navigationOpen"
          aria-controls="workspace-sidebar"
          @click="navigationOpen = !navigationOpen"
        >
          <X
            v-if="navigationOpen"
            :size="20"
          />
          <Menu
            v-else
            :size="20"
          />
        </button>
      </div>
      <div
        class="workspace-location"
        aria-label="当前位置"
      >
        <span>采购协作平台</span>
        <ChevronRight
          :size="14"
          aria-hidden="true"
        />
        <strong>{{ pageLabel }}</strong>
      </div>
      <span
        v-if="workspaceLabel"
        class="workspace-environment"
        :title="workspaceLabel"
      >{{ workspaceLabel }}</span>
      <div
        class="workspace-account"
        aria-label="当前账号"
      >
        <RouterLink
          to="/notifications"
          class="workspace-inbox"
          :class="{ 'has-unread': unreadCount > 0 }"
          :aria-label="unreadCount > 0 ? `打开站内信，${unreadCount} 条未读` : '打开站内信'"
          :title="unreadCount > 0 ? `${unreadCount} 条未读站内信` : '站内信'"
        >
          <Bell
            :size="18"
            aria-hidden="true"
          /><span>站内信</span>
          <span
            v-if="unreadCount > 0"
            class="notification-unread-badge"
            aria-hidden="true"
          >{{ unreadCount }}</span>
        </RouterLink>
        <span class="avatar">{{ auth.user.value?.username.slice(0, 1).toUpperCase() }}</span>
        <span class="account-copy">
          <strong>{{ auth.user.value?.username }}</strong>
          <small>{{ auth.user.value?.department.name }}</small>
        </span>
        <button
          class="icon-button"
          type="button"
          title="退出登录"
          aria-label="退出登录"
          :disabled="signingOut"
          @click="signOut"
        >
          <LogOut :size="18" />
        </button>
      </div>
      <p
        v-if="signOutError"
        class="workspace-account-error form-error"
        role="alert"
      >
        {{ signOutError }}
      </p>
    </header>

    <button
      v-if="navigationOpen"
      class="navigation-backdrop"
      type="button"
      aria-label="关闭导航遮罩"
      @click="navigationOpen = false"
    />
    <aside
      id="workspace-sidebar"
      :class="['sidebar', { open: navigationOpen }]"
    >
      <RouterLink
        class="brand"
        to="/"
        @click="navigationOpen = false"
      >
        <span class="brand-symbol">EA</span>
        <span>
          <small>ENTERPRISE OPERATIONS</small>
          <strong>Agent Hub</strong>
        </span>
      </RouterLink>

      <nav aria-label="主导航">
        <template
          v-for="{ menu, depth } in navigation"
          :key="menu.id"
        >
          <strong
            v-if="menu.kind === 'DIRECTORY'"
            class="nav-directory"
          >{{ menu.name }}</strong>
          <a
            v-else-if="menu.kind === 'EXTERNAL'"
            :href="menu.external_url || undefined"
            target="_blank"
            rel="noopener noreferrer"
          >{{ menu.name }}</a>
          <RouterLink
            v-else
            :to="menu.path || '/'"
            :class="{ 'is-current': isActivePath(menu.path) }"
            :aria-current="isActivePath(menu.path) ? 'location' : undefined"
            :style="{ paddingInlineStart: `${1 + depth * 0.875}rem` }"
            @click="navigationOpen = false"
          >
            <component
              :is="icons[menu.component_key as keyof typeof icons] || Menu"
              :size="18"
            />{{ menu.name }}
          </RouterLink>
        </template>
        <p
          v-if="auth.state?.accessError"
          class="form-error"
        >
          {{ auth.state.accessError }}
        </p>
      </nav>
      <div class="sidebar-footer">
        <span class="workspace-status-dot" />企业采购 · 协同工作空间
      </div>
    </aside>

    <main
      id="workspace-main"
      class="app-main"
      tabindex="-1"
    >
      <RouterView />
    </main>
  </div>
</template>
