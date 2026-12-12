import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { auth } from '../auth/store'
import AppShell from './AppShell.vue'
import { api } from '../api/client'

const replace = vi.fn(async () => {})
vi.mock('vue-router', () => ({ useRouter: () => ({ replace, currentRoute: { value: { name: "access-users", meta: { permission: "user:list" } } } }) }))
vi.mock('../auth/store', () => ({ auth: { user: { value: { id: 'employee-id', username: 'employee', department: { name: '研发部' }, roles: ['EMPLOYEE'] } }, logout: vi.fn(), refreshAccess: vi.fn(), can: vi.fn(), state: { routePermissions: {} } } }))
vi.mock('../api/client', () => ({ api: { notificationUnreadCount: vi.fn() } }))
const global = { stubs: { RouterLink: { template: '<a><slot /></a>' }, RouterView: true } }
beforeEach(() => { localStorage.removeItem('eah.layout.navigationCollapsed'); vi.clearAllMocks(); vi.mocked(api.notificationUnreadCount).mockResolvedValue(0); vi.mocked(auth.can).mockReturnValue(true); vi.mocked(auth.refreshAccess).mockResolvedValue(undefined) })

it('shows the exact unread count in red and removes the badge when all messages are read', async () => {
  vi.mocked(api.notificationUnreadCount).mockResolvedValue(27)
  const wrapper = mount(AppShell, { global })
  await flushPromises()
  expect(wrapper.get('.workspace-inbox').classes()).toContain('has-unread')
  expect(wrapper.get('.notification-unread-badge').text()).toBe('27')
  expect(wrapper.get('.workspace-inbox').attributes('aria-label')).toContain('27 条未读')
  vi.mocked(api.notificationUnreadCount).mockResolvedValue(0)
  window.dispatchEvent(new Event('notifications-changed'))
  await flushPromises()
  expect(wrapper.find('.notification-unread-badge').exists()).toBe(false)
  expect(wrapper.get('.workspace-inbox').classes()).not.toContain('has-unread')
  wrapper.unmount()
})

it('restores the collapsed navigation after remounting and allows reopening it', async () => {
  const first = mount(AppShell, { global })
  await first.get('button[aria-label="收起主导航"]').trigger('click')
  expect(first.get('button[aria-label="展开主导航"]').attributes('aria-expanded')).toBe('false')
  first.unmount()
  const restored = mount(AppShell, { global })
  expect(restored.get('.app-frame').classes()).toContain('navigation-collapsed')
  await restored.get('button[aria-label="展开主导航"]').trigger('click')
  expect(restored.get('.app-frame').classes()).not.toContain('navigation-collapsed')
  expect(restored.get('button[aria-label="收起主导航"]').attributes('aria-expanded')).toBe('true')
  restored.unmount()
})

it('places the account and logout inside the shared header and removes the sidebar account', () => {
  const wrapper = mount(AppShell, { global })
  expect(wrapper.get('.workspace-header .workspace-account').text()).toContain('employee')
  expect(wrapper.get('.workspace-header .workspace-account').text()).toContain('研发部')
  expect(wrapper.get('.sidebar').text()).not.toContain('employee')
  expect(wrapper.findAll('button[aria-label="退出登录"]')).toHaveLength(1)
  wrapper.unmount()
})

it('logs out through the fixed header before navigating to login', async () => {
  vi.mocked(auth.logout).mockResolvedValue(undefined)
  const wrapper = mount(AppShell, { global })
  await wrapper.get('button[aria-label="退出登录"]').trigger('click'); await flushPromises()
  expect(auth.logout).toHaveBeenCalledTimes(1)
  expect(replace).toHaveBeenCalledWith({ name: 'login' })
  wrapper.unmount()
})

it('keeps logout failures visible next to the account and allows retrying', async () => {
  vi.mocked(auth.logout).mockRejectedValueOnce(new Error('offline'))
  const wrapper = mount(AppShell, { global })
  await wrapper.get('button[aria-label="退出登录"]').trigger('click'); await flushPromises()
  expect(wrapper.get('.workspace-header [role=alert]').text()).toContain('退出尚未完成')
  expect(replace).not.toHaveBeenCalled()
  expect(wrapper.get('button[aria-label="退出登录"]').attributes('disabled')).toBeUndefined()
  wrapper.unmount()
})


it('keeps an authorized page after an individual grant operation returns 403', async () => {
  const wrapper = mount(AppShell, { global })
  window.dispatchEvent(new Event('access-permissions-changed')); await flushPromises()
  expect(auth.refreshAccess).toHaveBeenCalledOnce()
  expect(replace).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('leaves a page when refreshed permissions no longer permit that page', async () => {
  vi.mocked(auth.can).mockReturnValue(false)
  const wrapper = mount(AppShell, { global })
  window.dispatchEvent(new Event('access-permissions-changed')); await flushPromises()
  expect(replace).toHaveBeenCalledWith({ name: 'forbidden' })
  wrapper.unmount()
})
