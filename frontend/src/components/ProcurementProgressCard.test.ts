import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { api, ApiError } from '../api/client'
import type { ChatMessage, ChatTurn, ProcurementProgress } from '../api/types'
import ProcurementProgressCard from './ProcurementProgressCard.vue'

vi.mock('../api/client', () => ({ ApiError: class ApiError extends Error {}, api: { progressCandidates: vi.fn(), confirmProgress: vi.fn(), decideReminder: vi.fn() } }))
beforeEach(() => vi.clearAllMocks())
const purchase = { id: 'p1', title: '研发显示器', category: '显示器', quantity: 2, total_budget: '2000.00', created_at: '2026-11-30T00:00:00Z' }
function message(progress: ProcurementProgress): ChatMessage {
  return { id: 'm1', session_id: 's1', sender: 'ASSISTANT', content: '进度查询', status: 'COMPLETED', created_at: '', run_id: null, payload_json: { kind: 'PROCUREMENT_PROGRESS', progress } }
}
const selection: ProcurementProgress = { phase: 'SELECT', selection: { items: [purchase], total: 11, page: 1, page_size: 10 } }
const report: ProcurementProgress = {
  phase: 'REPORT', source_message_id: 'source', queried_at: '2026-11-30T01:00:00Z', reminder_decision: null,
  reports: [{ ...purchase, status: 'PENDING_APPROVAL', status_note: '审批中，等待当前审批人处理。', version: 1, updated_at: '', tasks: [{ id: 'task1', stage: 1, status: 'PENDING', assignee_name: '部门经理', comment: null, decided_at: null, updated_at: '2026-11-30T00:00:00Z' }] }],
  reminders: [{ task_id: 'task1', purchase_request_id: 'p1', version: 1, recipient_id: 'manager', recipient_name: '部门经理', title: '采购审批提醒', content: '请处理研发显示器采购申请。' }],
}
const global = { stubs: { RouterLink: { template: '<a><slot /></a>' } } }
function button(wrapper: ReturnType<typeof mount>, text: string) { return wrapper.findAll('button').find(row => row.text() === text)! }

it('requires confirmation and preserves selected requests across pages', async () => {
  const wrapper = mount(ProcurementProgressCard, { props: { message: message(selection) }, global })
  expect(api.confirmProgress).not.toHaveBeenCalled()
  expect(button(wrapper, '确认并查询进度').attributes('disabled')).toBeDefined()
  await wrapper.get('input[type=checkbox]').setValue(true)
  vi.mocked(api.progressCandidates).mockResolvedValue({ items: [{ ...purchase, id: 'p11' }], total: 11, page: 2, page_size: 10 })
  await button(wrapper, '下一页').trigger('click'); await flushPromises()
  await wrapper.get('input[type=checkbox]').setValue(true)
  const confirmed = { ...message({ ...selection, selected_requests: [purchase, { ...purchase, id: 'p11' }], selection_confirmed_at: '2026-11-30T01:00:00Z' }), status: 'CONFIRMED' as const }
  const turn = { assistant_message: message(report), source_message: confirmed } as ChatTurn
  vi.mocked(api.confirmProgress).mockResolvedValue(turn)
  await button(wrapper, '确认并查询进度').trigger('click'); await flushPromises()
  expect(api.confirmProgress).toHaveBeenCalledExactlyOnceWith('m1', ['p1', 'p11'])
  expect(wrapper.emitted('turn')?.[0]).toEqual([turn])
  expect(wrapper.emitted('update')?.[0]).toEqual([confirmed])
  expect(wrapper.text()).toContain('已提交查询')
  expect(wrapper.findAll('input')).toHaveLength(0)
  expect(wrapper.findAll('button')).toHaveLength(0)
  expect(api.decideReminder).not.toHaveBeenCalled()
})

it.each(['确认发送站内信', '暂不通知'])('previews the recipient and honors the explicit %s choice', async label => {
  const wrapper = mount(ProcurementProgressCard, { props: { message: message(report) }, global })
  expect(wrapper.text()).toContain('收件人：部门经理')
  expect(wrapper.text()).toContain('请处理研发显示器采购申请。')
  expect(api.decideReminder).not.toHaveBeenCalled()
  const action = label === '确认发送站内信' ? 'SEND' : 'SKIP'
  const updated = message({ ...report, reminder_decision: action })
  vi.mocked(api.decideReminder).mockResolvedValue(updated)
  await button(wrapper, label).trigger('click'); await flushPromises()
  expect(api.decideReminder).toHaveBeenCalledExactlyOnceWith('m1', action)
  await wrapper.setProps({ message: updated })
  expect(wrapper.findAll('button').some(row => row.text() === '确认发送站内信')).toBe(false)
  expect(wrapper.text()).toContain(action === 'SEND' ? '站内信已发送' : '未发送站内信')
})

it('shows reminder errors without reopening the submitted selection', async () => {
  const wrapper = mount(ProcurementProgressCard, { props: { message: message(report) }, global })
  vi.mocked(api.decideReminder).mockRejectedValueOnce(new Error('stale'))
  await button(wrapper, '确认发送站内信').trigger('click'); await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('操作失败')
  expect(wrapper.text()).toContain('如需再次查询，请发送新的查询请求')
  expect(wrapper.findAll('button').some(row => row.text().includes('刷新'))).toBe(false)
  expect(api.confirmProgress).not.toHaveBeenCalled()
})

it('offers no send action without pending approvers', () => {
  const wrapper = mount(ProcurementProgressCard, { props: { message: message({ ...report, reminders: [] }) }, global })
  expect(wrapper.text()).toContain('当前没有可通知的待审批人')
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('keeps all report operations in one accessible action group', () => {
  const wrapper = mount(ProcurementProgressCard, { props: { message: message(report) }, global })
  const actions = wrapper.get('[role="group"][aria-label="进度与通知操作"]')
  expect(actions.findAll('button').map(row => row.text())).toEqual(['确认发送站内信', '暂不通知'])
  expect(api.decideReminder).not.toHaveBeenCalled()
})

it('restores a submitted selection as a read-only summary and only enables a new query card', async () => {
  const confirmed = { ...message({ ...selection, selected_requests: [purchase] }), status: 'CONFIRMED' as const }
  const wrapper = mount(ProcurementProgressCard, { props: { message: confirmed }, global })
  expect(wrapper.get('[role=status]').text()).toContain('不能重新选择或再次提交')
  expect(wrapper.text()).toContain('研发显示器')
  expect(wrapper.findAll('input')).toHaveLength(0)
  expect(wrapper.findAll('button')).toHaveLength(0)
  await wrapper.setProps({ message: { ...message(selection), id: 'new-query' } })
  expect(wrapper.get('input[type=checkbox]').attributes('disabled')).toBeUndefined()
  await wrapper.get('input[type=checkbox]').setValue(true)
  expect(button(wrapper, '确认并查询进度').attributes('disabled')).toBeUndefined()
  expect(api.confirmProgress).not.toHaveBeenCalled()
})

it('keeps failed confirmations retryable and locks a stale tab after server rejection', async () => {
  const wrapper = mount(ProcurementProgressCard, { props: { message: message(selection) }, global })
  await wrapper.get('input[type=checkbox]').setValue(true)
  vi.mocked(api.confirmProgress).mockRejectedValueOnce(new Error('network'))
  await button(wrapper, '确认并查询进度').trigger('click'); await flushPromises()
  expect(wrapper.get<HTMLInputElement>('input[type=checkbox]').element.checked).toBe(true)
  expect(button(wrapper, '确认并查询进度').attributes('disabled')).toBeUndefined()
  vi.mocked(api.confirmProgress).mockRejectedValueOnce(Object.assign(new ApiError('本次查询已提交', 409, 'PROGRESS_SELECTION_CONFIRMED'), { code: 'PROGRESS_SELECTION_CONFIRMED' }))
  await button(wrapper, '确认并查询进度').trigger('click'); await flushPromises()
  expect(wrapper.text()).toContain('已提交查询')
  expect(wrapper.findAll('input')).toHaveLength(0)
  expect(wrapper.findAll('button')).toHaveLength(0)
})

it('submits once while the confirmation request is in flight', async () => {
  let resolve!: (turn: ChatTurn) => void
  vi.mocked(api.confirmProgress).mockReturnValue(new Promise(value => { resolve = value }))
  const wrapper = mount(ProcurementProgressCard, { props: { message: message(selection) }, global })
  await wrapper.get('input[type=checkbox]').setValue(true)
  const submit = button(wrapper, '确认并查询进度')
  await submit.trigger('click')
  await submit.trigger('click')
  expect(api.confirmProgress).toHaveBeenCalledTimes(1)
  expect(wrapper.get('input').attributes('disabled')).toBeDefined()
  resolve({ assistant_message: message(report) } as ChatTurn)
  await flushPromises()
  expect(wrapper.findAll('input')).toHaveLength(0)
  expect(wrapper.findAll('button')).toHaveLength(0)
})
