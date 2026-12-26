import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import NotificationsView from './NotificationsView.vue'

const push = vi.fn()
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('../api/client', () => ({ ApiError: class ApiError extends Error {}, api: { notifications: vi.fn(), readNotification: vi.fn() } }))
const notification = { id: 'n1', task_id: 't1', kind: 'APPROVAL_REMINDER' as const, request_id: 'request-1', title: '审批提醒', content: '请审批显示器申请', created_at: '2026-11-30T00:00:00Z', read_at: null }
beforeEach(() => { vi.clearAllMocks(); vi.mocked(api.notifications).mockResolvedValue({ items: [notification], total: 1, page: 1, page_size: 20 }) })
it.each(['APPROVAL_REMINDER', 'APPROVAL_PENDING'] as const)('opens the assigned task for %s', async kind => {
  const item = { ...notification, kind }
  vi.mocked(api.notifications).mockResolvedValue({ items: [item], total: 1, page: 1, page_size: 20 })
  const changed = vi.fn()
  window.addEventListener('notifications-changed', changed)
  const wrapper = mount(NotificationsView); await flushPromises()
  expect(wrapper.text()).toContain('请审批显示器申请')
  vi.mocked(api.readNotification).mockResolvedValue({ ...item, read_at: '2026-11-30T01:00:00Z' })
  await wrapper.findAll('button').find(row => row.text() === '查看审批任务')!.trigger('click'); await flushPromises()
  expect(api.readNotification).toHaveBeenCalledExactlyOnceWith('n1')
  expect(push).toHaveBeenCalledWith('/approvals/t1')
  expect(changed).toHaveBeenCalledOnce()
  window.removeEventListener('notifications-changed', changed)
  wrapper.unmount()
})
it('keeps a failed read visible without navigating away', async () => {
  const wrapper = mount(NotificationsView); await flushPromises()
  vi.mocked(api.readNotification).mockRejectedValue(new Error('offline'))
  await wrapper.findAll('button').find(row => row.text() === '查看审批任务')!.trigger('click'); await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('操作失败')
  expect(push).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('opens the applicant’s purchase detail for an approval result', async () => {
  const result = { ...notification, kind: 'APPROVAL_RESULT' as const, request_id: 'request-1', title: '采购申请第 1 级审批已通过', content: '本级审批已通过，尚未全部通过。' }
  vi.mocked(api.notifications).mockResolvedValue({ items: [result], total: 1, page: 1, page_size: 20 })
  vi.mocked(api.readNotification).mockResolvedValue({ ...result, read_at: '2026-11-30T01:00:00Z' })
  const wrapper = mount(NotificationsView); await flushPromises()
  expect(wrapper.text()).toContain('尚未全部通过')
  expect(wrapper.findAll('button').some(row => row.text() === '查看审批任务')).toBe(false)
  await wrapper.findAll('button').find(row => row.text() === '查看采购申请')!.trigger('click'); await flushPromises()
  expect(api.readNotification).toHaveBeenCalledExactlyOnceWith('n1')
  expect(push).toHaveBeenCalledExactlyOnceWith('/procurements/request-1')
  wrapper.unmount()
})

it('opens the approved purchase from a procurement handoff', async () => {
  const handoff = { ...notification, kind: 'PROCUREMENT_HANDOFF' as const, title: '采购申请已通过，请跟进采购' }
  vi.mocked(api.notifications).mockResolvedValue({ items: [handoff], total: 1, page: 1, page_size: 20 })
  vi.mocked(api.readNotification).mockResolvedValue({ ...handoff, read_at: '2026-12-08T01:00:00Z' })
  const wrapper = mount(NotificationsView); await flushPromises()
  await wrapper.findAll('button').find(row => row.text() === '查看采购申请')!.trigger('click'); await flushPromises()
  expect(api.readNotification).toHaveBeenCalledExactlyOnceWith('n1')
  expect(push).toHaveBeenCalledExactlyOnceWith('/procurements/request-1')
  wrapper.unmount()
})
