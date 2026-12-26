import { computed, reactive } from "vue"

import { accessApi, type AccessMenu } from "../api/access"
import { api } from "../api/client"
import type { User } from "../api/types"
import { clearAccessSession, rememberUsername, restoreRememberedSession, saveAccessSession } from './session'

const state = reactive<{ user: User | null; loading: boolean; initialized: boolean; menus: AccessMenu[]; accessError: string; routePermissions: Record<string, string[]> }>({
  menus: [], accessError: "", routePermissions: {},
  user: null,
  loading: false,
  initialized: false,
})

async function login(username: string, password: string, remember = false): Promise<void> {
  state.loading = true
  try {
    const response = await api.login(username, password, remember)
    saveAccessSession(response)
    rememberUsername(remember ? username : null)
    state.user = response.user
    state.initialized = true
  } finally {
    state.loading = false
  }
}

async function ensureLoaded(): Promise<boolean> {
  if (state.initialized) return state.user !== null
  state.loading = true
  try {
    if (sessionStorage.getItem('access_token')) {
      try { state.user = await api.me(); return true }
      catch { clearAccessSession() }
    }
    const restored = await restoreRememberedSession()
    state.user = restored?.user || null
    return Boolean(restored)
  } catch {
    clearAccessSession()
    state.user = null
    return false
  } finally {
    state.loading = false
    state.initialized = true
  }
}

function clearSession(): void {
  state.menus = []; state.routePermissions = {}; state.accessError = "";
  clearAccessSession()
  state.user = null
  state.initialized = true
}

async function logout(): Promise<void> {
  await api.logout()
  clearSession()
}

async function refreshAccess(): Promise<void> {
  try {
    const result = await accessApi.me()
    state.user = result.user; state.routePermissions = result.route_permissions; state.menus = result.menus; state.accessError = ""
  } catch (caught) {
    state.menus = []; state.accessError = "权限读取失败，请重试。"
    throw caught
  }
}
function can(code: string): boolean { return state.user?.permissions?.includes(code) === true }

export const auth = {
  refreshAccess,
  can,
  state,
  user: computed(() => state.user),
  isAuthenticated: computed(() => state.user !== null),
  login,
  ensureLoaded,
  logout,
  clearSession,
}
