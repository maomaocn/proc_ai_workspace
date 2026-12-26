import type { LoginResponse } from '../api/types'

const rememberedKey = 'eah_remembered_username'
let restoring: Promise<LoginResponse | null> | undefined

export function rememberedUsername(): string {
  try { return localStorage.getItem(rememberedKey) || '' } catch { return '' }
}
export function rememberUsername(username: string | null) {
  try {
    if (username) localStorage.setItem(rememberedKey, username)
    else localStorage.removeItem(rememberedKey)
  } catch { /* Remembering an account is optional when browser storage is unavailable. */ }
}
export function saveAccessSession(response: LoginResponse) {
  sessionStorage.setItem('access_token', response.access_token)
  sessionStorage.setItem('access_expires_at', response.expires_at)
}
export function clearAccessSession() {
  sessionStorage.removeItem('access_token')
  sessionStorage.removeItem('access_expires_at')
}
export async function restoreRememberedSession(): Promise<LoginResponse | null> {
  if (restoring) return restoring
  restoring = (async () => {
    const root = `${import.meta.env.VITE_API_BASE_URL || '/api'}/api/v1`
    const response = await fetch(`${root}/auth/refresh`, { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
    if (!response.ok) throw new Error('登录状态恢复失败')
    const result = await response.json() as LoginResponse | null
    if (result) saveAccessSession(result)
    else clearAccessSession()
    return result
  })()
  try { return await restoring } finally { restoring = undefined }
}
export async function accessToken(): Promise<string | null> {
  const current = sessionStorage.getItem('access_token')
  const expires = sessionStorage.getItem('access_expires_at')
  if (current && expires && Date.parse(expires) <= Date.now() + 30000) {
    return (await restoreRememberedSession())?.access_token || null
  }
  return current
}
