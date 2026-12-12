import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, ApiError } from '../api/client'
import type { Procurement, ProcurementSubmission } from '../api/types'
import ProcurementActionDialog from './ProcurementActionDialog.vue'

vi.mock('../api/client', () => ({ ApiError: class extends Error {}, api: { deleteProcurement: vi.fn(), deleteProcurements: vi.fn(), cancelProcurement: vi.fn(), reopenProcurement: vi.fn(), requestProcurementVoid: vi.fn() } }))
enableAutoUnmount(afterEach)
beforeEach(() => vi.clearAllMocks())
const item = { id: 'p1', title: '研发电脑采购', version: 5, status: 'APPROVED' } as Procurement
const global = { stubs: { Teleport: true } }
function button(wrapper: ReturnType<typeof mount>, label: string) { return wrapper.findAll('button').find(row => row.text() === label)! }

it('requires a meaningful void reason and retains the same idempotency key on retry', async () => {
  const wrapper = mount(ProcurementActionDialog, { props: { request: { action: 'void', items: [item] } }, global })
  await flushPromises()
  await wrapper.get('textarea').setValue('   ')
  await button(wrapper, '提交作废审批').trigger('click')
  expect(wrapper.get('[role=alert]').text()).toContain('至少需要 5 个字符')
  expect(api.requestProcurementVoid).not.toHaveBeenCalled()
  await wrapper.get('textarea').setValue('  需求取消，无需继续采购  ')
  vi.mocked(api.requestProcurementVoid).mockRejectedValueOnce(new ApiError('状态已变化，请刷新后重试', 409, 'STATE_CONFLICT'))
  await button(wrapper, '提交作废审批').trigger('click'); await flushPromises()
  expect(wrapper.get('[role=alertdialog]').text()).toContain('状态已变化')
  expect(wrapper.emitted('complete')).toBeUndefined()
  const key = vi.mocked(api.requestProcurementVoid).mock.calls[0]![3]
  vi.mocked(api.requestProcurementVoid).mockResolvedValue({} as ProcurementSubmission)
  await button(wrapper, '提交作废审批').trigger('click'); await flushPromises()
  expect(api.requestProcurementVoid).toHaveBeenLastCalledWith('p1', 5, '需求取消，无需继续采购', key)
  expect(wrapper.emitted('complete')?.[0]).toEqual(['void', ['p1']])
})

it('does not send a duplicate withdrawal while the first request is pending', async () => {
  let resolve!: (value: Awaited<ReturnType<typeof api.cancelProcurement>>) => void
  vi.mocked(api.cancelProcurement).mockReturnValue(new Promise(done => { resolve = done }))
  const wrapper = mount(ProcurementActionDialog, { props: { request: { action: 'withdraw', items: [{ ...item, status: 'PENDING_APPROVAL' }] } }, global })
  await button(wrapper, '确认撤销').trigger('click')
  await button(wrapper, '处理中…').trigger('click')
  expect(api.cancelProcurement).toHaveBeenCalledTimes(1)
  expect(button(wrapper, '取消').attributes('disabled')).toBeDefined()
  await wrapper.get('[role=alertdialog]').trigger('keydown', { key: 'Escape' })
  expect(wrapper.emitted('close')).toBeUndefined()
  resolve({ request_id: 'p1', purchase_status: 'CANCELLED', version: 6 })
  await flushPromises()
  expect(wrapper.emitted('complete')?.[0]).toEqual(['withdraw', ['p1']])
})
