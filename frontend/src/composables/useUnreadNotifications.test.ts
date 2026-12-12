import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, ref } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { notifyNotificationsChanged, NOTIFICATIONS_STORAGE_KEY } from '../notifications'
import { useUnreadNotifications } from './useUnreadNotifications'

vi.mock('../api/client', () => ({ api: { notificationUnreadCount: vi.fn() } }))
beforeEach(() => {
  vi.useFakeTimers()
  vi.mocked(api.notificationUnreadCount).mockReset().mockResolvedValue(0)
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
})
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })
function host(account = ref<string | undefined>('a')) {
  return mount(defineComponent({ setup() {
    const { unreadCount } = useUnreadNotifications(() => account.value)
    return () => h('span', String(unreadCount.value))
  } }))
}

it('polls while visible and stops all polling/listeners on unmount', async () => {
  vi.mocked(api.notificationUnreadCount).mockResolvedValueOnce(3).mockResolvedValue(4)
  const wrapper = host(); await flushPromises()
  expect(wrapper.text()).toBe('3')
  await vi.advanceTimersByTimeAsync(30_000); await flushPromises()
  expect(wrapper.text()).toBe('4')
  expect(api.notificationUnreadCount).toHaveBeenCalledTimes(2)
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
  await vi.advanceTimersByTimeAsync(30_000)
  expect(api.notificationUnreadCount).toHaveBeenCalledTimes(2)
  wrapper.unmount()
  await vi.advanceTimersByTimeAsync(60_000)
  window.dispatchEvent(new Event('focus'))
  expect(api.notificationUnreadCount).toHaveBeenCalledTimes(2)
})

it('refreshes after reads in this window, other windows, and when returning to the page', async () => {
  vi.mocked(api.notificationUnreadCount).mockResolvedValue(2)
  const wrapper = host(); await flushPromises()
  vi.mocked(api.notificationUnreadCount).mockResolvedValue(1)
  notifyNotificationsChanged(); await flushPromises()
  expect(wrapper.text()).toBe('1')
  vi.mocked(api.notificationUnreadCount).mockResolvedValue(0)
  window.dispatchEvent(new StorageEvent('storage', { key: NOTIFICATIONS_STORAGE_KEY }))
  await flushPromises()
  expect(wrapper.text()).toBe('0')
  vi.mocked(api.notificationUnreadCount).mockResolvedValue(5)
  window.dispatchEvent(new Event('focus')); await flushPromises()
  expect(wrapper.text()).toBe('5')
  wrapper.unmount()
})

it('discards a stale count from a previous account', async () => {
  let finishOld!: (value: number) => void
  vi.mocked(api.notificationUnreadCount).mockReturnValueOnce(new Promise(resolve => { finishOld = resolve }))
  const account = ref<string | undefined>('first')
  const wrapper = host(account)
  vi.mocked(api.notificationUnreadCount).mockResolvedValue(1)
  account.value = 'second'; await flushPromises()
  expect(wrapper.text()).toBe('1')
  finishOld(99); await flushPromises()
  expect(wrapper.text()).toBe('1')
  account.value = undefined; await flushPromises()
  expect(wrapper.text()).toBe('0')
  wrapper.unmount()
})

it('keeps the last known count through a temporary network failure', async () => {
  vi.mocked(api.notificationUnreadCount).mockResolvedValueOnce(7).mockRejectedValue(new Error('offline'))
  const wrapper = host(); await flushPromises()
  window.dispatchEvent(new Event('focus')); await flushPromises()
  expect(wrapper.text()).toBe('7')
  wrapper.unmount()
})
