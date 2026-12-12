import { createRouter, createWebHistory } from "vue-router"

import { auth } from "./auth/store"
import { routePermissions } from "./auth/routePermissions"
import AppShell from "./components/AppShell.vue"
import ApprovalDetailView from "./views/ApprovalDetailView.vue"
import ApprovalRulesView from "./views/ApprovalRulesView.vue"
import ApprovalsView from "./views/ApprovalsView.vue"
import AssistantView from "./views/AssistantView.vue"
import DashboardView from "./views/DashboardView.vue"
import KnowledgeDocumentView from "./views/KnowledgeDocumentView.vue"
import KnowledgeView from "./views/KnowledgeView.vue"
import ForbiddenView from "./views/ForbiddenView.vue"
import InventoryView from "./views/InventoryView.vue"
import AgentRunDetailView from "./views/AgentRunDetailView.vue"
import AgentRunsView from "./views/AgentRunsView.vue"
import LoginView from "./views/LoginView.vue"
import ForgotPasswordView from './views/ForgotPasswordView.vue'
import AccountSecurityView from './views/AccountSecurityView.vue'
import NotFoundView from "./views/NotFoundView.vue"
import ProcurementDetailView from "./views/ProcurementDetailView.vue"
import ProcurementCopiesView from "./views/ProcurementCopiesView.vue"
import ProcurementFormView from "./views/ProcurementFormView.vue"
import ProcurementsView from "./views/ProcurementsView.vue"
import SuppliersView from "./views/SuppliersView.vue"
import MCPToolsView from "./views/MCPToolsView.vue"
import WorkflowRunDetailView from "./views/WorkflowRunDetailView.vue"
import WorkflowRunsView from "./views/WorkflowRunsView.vue"

import AccessManagementView from "./views/AccessManagementView.vue"
import MyAccessView from "./views/MyAccessView.vue"
import NotificationsView from "./views/NotificationsView.vue"

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", name: "login", component: LoginView, meta: { public: true } },
    { path: '/forgot-password', name: 'forgot-password', component: ForgotPasswordView, meta: { public: true } },
    {
      path: "/",
      component: AppShell,
      children: [
        { path: 'notifications', name: 'notifications', component: NotificationsView },
        { path: 'my-access', name: 'my-access', component: MyAccessView },
        ...(['users', 'create', 'roles', 'permissions', 'groups', 'menus', 'delegation'] as const).map(section => ({ path: `admin/access/${section}`, name: `access-${section}`, component: AccessManagementView, meta: { permission: ({ users: 'user:list', create: 'user:create', roles: 'role:list', permissions: 'permission:list', groups: 'group:list', menus: 'menu:list', delegation: 'delegation:view' })[section] } })),
        { path: 'admin/account-security', name: 'account-security', component: AccountSecurityView, meta: { permission: 'user:list' } },
        { path: "", name: "dashboard", component: DashboardView },
        { path: "assistant/:sessionId?", name: "assistant", component: AssistantView },
        { path: "knowledge", name: "knowledge", component: KnowledgeView },
        {
          path: "knowledge/documents/:documentId",
          name: "knowledge-document",
          component: KnowledgeDocumentView,
        },
        { path: "procurement-copies", name: "procurement-copies", component: ProcurementCopiesView, meta: { permission: "procurement:copy:view" } },
        { path: "procurements", name: "procurements", component: ProcurementsView },
        { path: "procurements/new", name: "procurement-new", component: ProcurementFormView },
        {
          path: "procurements/:requestId",
          name: "procurement-detail",
          component: ProcurementDetailView,
        },
        { path: "inventory", name: "inventory", component: InventoryView },
        {
          path: "approvals",
          name: "approvals",
          component: ApprovalsView,
          meta: { permission: "approval:use" },
        },
        {
          path: "approvals/:taskId",
          name: "approval-detail",
          component: ApprovalDetailView,
          meta: { permission: "approval:use" },
        },
        {
          path: "admin/approval-rules",
          name: "approval-rules",
          component: ApprovalRulesView,
          meta: { permission: "approval_rule:manage" },
        },
        {
          path: "suppliers",
          name: "suppliers",
          component: SuppliersView,
          meta: { permission: "supplier:view" },
        },
        {
          path: "workflows/runs",
          name: "workflow-runs",
          component: WorkflowRunsView,
          meta: { permission: "ops:view" },
        },
        {
          path: "workflows/runs/:runId",
          name: "workflow-run-detail",
          component: WorkflowRunDetailView,
          meta: { permission: "ops:view" },
        },
        {
          path: "tools/:toolId?",
          name: "mcp-tools",
          component: MCPToolsView,
          meta: { permission: "ops:view" },
        },
        {
          path: "agent-runs",
          name: "agent-runs",
          component: AgentRunsView,
          meta: { permission: "ops:view" },
        },
        {
          path: "agent-runs/:runId",
          name: "agent-run-detail",
          component: AgentRunDetailView,
          meta: { permission: "ops:view" },
        },
      ],
    },
    { path: "/403", name: "forbidden", component: ForbiddenView },
    {
      path: "/:pathMatch(.*)*",
      name: "not-found",
      component: NotFoundView,
      meta: { public: true },
    },
  ],
})

router.beforeEach(async (to) => {
  if (to.meta.public) {
    if (to.name === "login" && await auth.ensureLoaded()) return { name: "dashboard" }
    return true
  }
  if (await auth.ensureLoaded()) {
    if (to.name === 'forbidden') return true
    try { await auth.refreshAccess() } catch { return { name: 'forbidden' } }
    const required = routePermissions(to.name, to.meta.permission, auth.state.routePermissions)
    if (!required.every(code => auth.can(code))) return { name: 'forbidden' }
    return true
  }
  return { name: "login", query: { redirect: to.fullPath } }
})

export default router
