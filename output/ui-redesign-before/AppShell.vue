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
} from "@lucide/vue"
import { computed, onMounted, onUnmounted, ref } from "vue"
import { useRouter } from "vue-router"

import { auth } from "../auth/store"
import { routePermissions } from "../auth/routePermissions"

const router = useRouter()
const navigationOpen = ref(false)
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
  <div class="app-frame">
    <header class="workspace-header">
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
          class="secondary-button"
          aria-label="打开站内信"
        >
          站内信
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

    <aside :class="['sidebar', { open: navigationOpen }]">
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
            :style="{ paddingLeft: `${16 + depth * 14}px` }"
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
    </aside>

    <main class="app-main">
      <RouterView />
    </main>
  </div>
</template>
