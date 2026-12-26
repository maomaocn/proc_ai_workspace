import { beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { auth } from './store'
import type { LoginResponse } from '../api/types'

vi.mock('../api/client', () => ({ api: { login: vi.fn(), logout: vi.fn(), me: vi.fn() } }))
const response: LoginResponse = { access_token: 'access-only', token_type: 'bearer', expires_at: new Date(Date.now() + 3600000).toISOString(), user: { id: 'u1', username: 'employee', department: { id: 'd1', name: '研发部' }, roles: ['EMPLOYEE'], is_active: true, created_at: '' } }
beforeEach(() => { vi.clearAllMocks(); vi.restoreAllMocks(); localStorage.clear(); sessionStorage.clear(); auth.clearSession(); auth.state.initialized = false })

it('passes remember consent, stores no password, and clears remembered login on logout', async () => {
  vi.mocked(api.login).mockResolvedValue(response)
  vi.mocked(api.logout).mockResolvedValue(undefined)
  await auth.login('employee', 'PrivatePassword123!', true)
  expect(api.login).toHaveBeenCalledWith('employee', 'PrivatePassword123!', true)
  expect(localStorage.getItem('eah_remembered_username')).toBe('employee')
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('PrivatePassword')
  await auth.logout()
  expect(api.logout).toHaveBeenCalledOnce()
  expect(auth.user.value).toBeNull()
  expect(sessionStorage.getItem('access_token')).toBeNull()
})

it('does not remember an account when consent is absent', async () => {
  localStorage.setItem('eah_remembered_username', 'previous')
  vi.mocked(api.login).mockResolvedValue(response)
  await auth.login('employee', 'PrivatePassword123!', false)
  expect(localStorage.getItem('eah_remembered_username')).toBeNull()
})

it('recovers a login in a new tab using the remembered cookie', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }))
  expect(await auth.ensureLoaded()).toBe(true)
  expect(auth.user.value?.username).toBe('employee')
  expect(api.me).not.toHaveBeenCalled()
})

it('keeps the current state if server logout fails so the user can retry', async () => {
  vi.mocked(api.login).mockResolvedValue(response)
  await auth.login('employee', 'PrivatePassword123!')
  vi.mocked(api.logout).mockRejectedValue(new Error('offline'))
  await expect(auth.logout()).rejects.toThrow('offline')
  expect(auth.user.value?.id).toBe('u1')
})
