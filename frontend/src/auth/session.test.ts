import { beforeEach, expect, it, vi } from 'vitest'
import type { LoginResponse } from '../api/types'
import { accessToken, rememberedUsername, rememberUsername, restoreRememberedSession, saveAccessSession } from './session'

const response: LoginResponse = { access_token: 'new-access-token', token_type: 'bearer', expires_at: new Date(Date.now() + 3600000).toISOString(), user: { id: 'u1', username: 'employee', department: { id: 'd1', name: '研发部' }, roles: ['EMPLOYEE'], is_active: true, created_at: '' } }
beforeEach(() => { localStorage.clear(); sessionStorage.clear(); vi.restoreAllMocks() })

it('remembers only the account name and can remove the preference', () => {
  rememberUsername('employee'); expect(rememberedUsername()).toBe('employee')
  expect(Object.keys(localStorage)).toEqual(['eah_remembered_username'])
  rememberUsername(null); expect(rememberedUsername()).toBe('')
})

it('restores via cookies and shares a single refresh across concurrent requests', async () => {
  saveAccessSession({ ...response, access_token: 'expired', expires_at: new Date(Date.now() - 1000).toISOString() })
  const fetcher = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }))
  expect(await Promise.all([accessToken(), accessToken()])).toEqual(['new-access-token', 'new-access-token'])
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher).toHaveBeenCalledWith('/api/api/v1/auth/refresh', expect.objectContaining({ method: 'POST', credentials: 'same-origin', cache: 'no-store' }))
  expect(sessionStorage.getItem('access_token')).toBe('new-access-token')
  expect(localStorage.getItem('access_token')).toBeNull()
})

it('removes an expired access session when remembered login is no longer valid', async () => {
  saveAccessSession(response)
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('null', { status: 200 }))
  expect(await restoreRememberedSession()).toBeNull()
  expect(sessionStorage.getItem('access_token')).toBeNull()
})
