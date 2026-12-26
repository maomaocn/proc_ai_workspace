import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { api } from '../api/client'
import type { Page, Procurement } from '../api/types'
import ProcurementsView from './ProcurementsView.vue'

const route = reactive({ query: {} as Record<string, string> })
const push = vi.fn()
const replace = vi.fn(async (location: { query: Record<string, string | undefined> }) => {
  route.query = Object.fromEntries(Object.entries(location.query).filter((entry): entry is [string, string] => entry[1] !== undefined))
})
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => ({ replace, push }) }))
vi.mock('../api/client', () => ({ ApiError: class extends Error {}, api: { procurements: vi.fn(), deleteProcurement: vi.fn(), deleteProcurements: vi.fn(), cancelProcurement: vi.fn(), reopenProcurement: vi.fn(), requestProcurementVoid: vi.fn() } }))
vi.mock('../auth/store', () => ({ auth: { user: { value: { id: 'employee', roles: ['EMPLOYEE'] } } } }))
const rows: Procurement[] = Array.from({ length: 25 }, (_, index) => ({
  id: `p-${index + 1}`, requester_id: 'employee', requester: { id: 'employee', username: 'employee' },
  title: `笔记本采购 ${index + 1}`, category: '电脑', item_description: '办公', quantity: 1,
  unit_price_limit: '5000.00', total_budget: '5000.00', purpose: '办公', priority: 'NORMAL',
  notes: null, status: index < 15 ? 'DRAFT' : 'APPROVED', version: 1, linked_run_id: null,
  created_at: '2026-11-24T00:00:00Z', updated_at: '2026-11-24T00:00:00Z',
}))
const global = { stubs: { RouterLink: { template: '<a><slot /></a>' } } }
async function response(params = ''): Promise<Page<Procurement>> {
  const query = new URLSearchParams(params)
  const page = Number(query.get('page') || 1), page_size = Number(query.get('page_size') || 10)
  const filtered = rows.filter(row => (!query.get('status') || row.status === query.get('status')) && (!query.get('query') || row.title.includes(query.get('query')!)))
  return { items: filtered.slice((page - 1) * page_size, page * page_size), page, page_size, total: filtered.length }
}
const lastQuery = () => {
  const calls = vi.mocked(api.procurements).mock.calls
  return new URLSearchParams(calls[calls.length - 1]![0])
}
beforeEach(() => {
  vi.clearAllMocks(); route.query = {}
  vi.mocked(api.procurements).mockImplementation(response)
})

it('uses server pages, shows totals and navigates first, middle and final pages', async () => {
  const wrapper = mount(ProcurementsView, { global }); await flushPromises()
  expect(lastQuery().get('page_size')).toBe('10')
  expect(wrapper.findAll('tbody tr')).toHaveLength(10)
  expect(wrapper.get('.pagination-summary').text()).toContain('共 25 条 · 第 1–10 条')
  const previous = () => wrapper.findAll('button').find(button => button.text() === '上一页')!
  const next = () => wrapper.findAll('button').find(button => button.text() === '下一页')!
  expect(previous().attributes('disabled')).toBeDefined()
  await next().trigger('click'); await flushPromises()
  expect(lastQuery().get('page')).toBe('2')
  expect(wrapper.find('tbody').text()).toContain('笔记本采购 11')
  expect(wrapper.get('[aria-current=page]').text()).toBe('2')
  await wrapper.get('button[aria-label="第 3 页"]').trigger('click'); await flushPromises()
  expect(wrapper.findAll('tbody tr')).toHaveLength(5)
  expect(wrapper.get('.pagination-summary').text()).toContain('第 21–25 条')
  expect(next().attributes('disabled')).toBeDefined()
  expect(route.query).toMatchObject({ page: '3', page_size: '10' })
  wrapper.unmount()
})

it('resets searches and page sizes to page one while paging keeps applied filters', async () => {
  const wrapper = mount(ProcurementsView, { global }); await flushPromises()
  await wrapper.get('button[aria-label="第 2 页"]').trigger('click'); await flushPromises()
  await wrapper.get('.filter-bar input').setValue('笔记本')
  await wrapper.get('.filter-bar select').setValue('DRAFT')
  await wrapper.get('.filter-bar').trigger('submit'); await flushPromises()
  expect(lastQuery().get('page')).toBe('1')
  expect(lastQuery().get('status')).toBe('DRAFT')
  await wrapper.get('.filter-bar input').setValue('尚未提交的搜索')
  await wrapper.get('button[aria-label="第 2 页"]').trigger('click'); await flushPromises()
  expect(lastQuery().get('query')).toBe('笔记本')
  expect(wrapper.findAll('tbody tr')).toHaveLength(5)
  await wrapper.get('.pagination-summary select').setValue('20'); await flushPromises()
  expect(lastQuery().get('page')).toBe('1')
  expect(lastQuery().get('page_size')).toBe('20')
  expect(lastQuery().get('status')).toBe('DRAFT')
  expect(wrapper.findAll('tbody tr')).toHaveLength(15)
  wrapper.unmount()
})

it('restores URL paging and corrects pages beyond the current last page', async () => {
  route.query = { page: '99', page_size: '10', query: '笔记本', status: 'DRAFT' }
  const wrapper = mount(ProcurementsView, { global }); await flushPromises()
  expect(vi.mocked(api.procurements).mock.calls.map(call => new URLSearchParams(call[0]).get('page'))).toEqual(['99', '2'])
  expect(wrapper.get('[aria-current=page]').text()).toBe('2')
  expect(wrapper.findAll('tbody tr')).toHaveLength(5)
  expect(route.query.page).toBe('2')
  expect(wrapper.get<HTMLInputElement>('.filter-bar input').element.value).toBe('笔记本')
  wrapper.unmount()
})

it('retains the last successful page on network errors and retries the failed page', async () => {
  const wrapper = mount(ProcurementsView, { global }); await flushPromises()
  vi.mocked(api.procurements).mockRejectedValueOnce(new Error('offline'))
  await wrapper.get('button[aria-label="第 2 页"]').trigger('click'); await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('当前保留上次加载的结果')
  expect(wrapper.get('[aria-current=page]').text()).toBe('1')
  expect(wrapper.findAll('tbody tr')).toHaveLength(10)
  await wrapper.findAll('button').find(button => button.text() === '重试')!.trigger('click'); await flushPromises()
  expect(wrapper.get('[aria-current=page]').text()).toBe('2')
  vi.mocked(api.procurements).mockRejectedValueOnce(new Error('offline'))
  await wrapper.get('.pagination-summary select').setValue('50'); await flushPromises()
  expect(wrapper.get<HTMLSelectElement>('.pagination-summary select').element.value).toBe('10')
  expect(wrapper.get('[aria-current=page]').text()).toBe('2')
  wrapper.unmount()
})

it('shows filtered empty results with zero totals and disabled pagination', async () => {
  const wrapper = mount(ProcurementsView, { global }); await flushPromises()
  await wrapper.get('.filter-bar input').setValue('不存在的资料')
  await wrapper.get('.filter-bar').trigger('submit'); await flushPromises()
  expect(wrapper.text()).toContain('没有符合条件的采购申请')
  expect(wrapper.get('.pagination-summary').text()).toContain('共 0 条 · 第 0–0 条')
  expect(wrapper.get('.pagination-pages').findAll('button').every(button => button.attributes('disabled') !== undefined)).toBe(true)
  wrapper.unmount()
})

it('ignores stale search responses that arrive after the newest search', async () => {
  const wrapper = mount(ProcurementsView, { global }); await flushPromises()
  let first!: (value: Page<Procurement>) => void
  let second!: (value: Page<Procurement>) => void
  vi.mocked(api.procurements).mockImplementationOnce(() => new Promise(resolve => { first = resolve }))
  vi.mocked(api.procurements).mockImplementationOnce(() => new Promise(resolve => { second = resolve }))
  await wrapper.get('.filter-bar input').setValue('旧查询'); await wrapper.get('.filter-bar').trigger('submit')
  await wrapper.get('.filter-bar input').setValue('新查询'); await wrapper.get('.filter-bar').trigger('submit')
  second({ items: [{ ...rows[0]!, title: '新查询结果' }], total: 1, page: 1, page_size: 10 }); await flushPromises()
  first({ items: [{ ...rows[0]!, title: '旧查询结果' }], total: 1, page: 1, page_size: 10 }); await flushPromises()
  expect(wrapper.find('tbody').text()).toContain('新查询结果')
  expect(wrapper.find('tbody').text()).not.toContain('旧查询结果')
  expect(route.query.query).toBe('新查询')
  wrapper.unmount()
})

it('shows owner actions by status and never offers deletion for active approvals or other owners', async () => {
  const statuses = ['DRAFT', 'CLOSED', 'CANCELLED', 'VOIDED', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'VOID_PENDING', 'ORDERED', 'RECEIVED'] as const
  const items: Procurement[] = statuses.map((status, index) => ({ ...rows[0]!, id: `state-${index}`, title: status, status }))
  items.push({ ...items[0]!, id: 'foreign', title: '其他申请人', requester_id: 'other' })
  vi.mocked(api.procurements).mockResolvedValue({ items, total: items.length, page: 1, page_size: 20 })
  const wrapper = mount(ProcurementsView, { global }); await flushPromises()
  expect(wrapper.findAll('th').map(row => row.text())).toContain('操作')
  const tableRows = wrapper.findAll('tbody tr')
  for (const [index, item] of items.entries()) {
    const row = tableRows[index]!
    const labels = row.findAll('button').map(button => button.text())
    const deletable = ['DRAFT', 'CLOSED', 'CANCELLED', 'REJECTED', 'VOIDED'].includes(item.status) && item.requester_id === 'employee'
    expect(labels.includes('删除')).toBe(deletable)
    expect(row.get('input').attributes('disabled') === undefined).toBe(deletable)
    expect(labels.includes('编辑')).toBe(['DRAFT', 'REJECTED', 'CANCELLED'].includes(item.status) && item.requester_id === 'employee')
    expect(labels.includes('撤销')).toBe(item.status === 'PENDING_APPROVAL')
    expect(labels.includes('申请作废')).toBe(item.status === 'APPROVED')
  }
  wrapper.unmount()
})

it('deletes a single record only after explicit confirmation', async () => {
  const wrapper = mount(ProcurementsView, { global: { stubs: { ...global.stubs, Teleport: true } } }); await flushPromises()
  await wrapper.findAll('tbody tr')[0]!.findAll('button').find(button => button.text() === '删除')!.trigger('click')
  expect(api.deleteProcurement).not.toHaveBeenCalled()
  expect(wrapper.get('[role=alertdialog]').text()).toContain('笔记本采购 1')
  vi.mocked(api.deleteProcurement).mockResolvedValue({ deleted_ids: ['p-1'] })
  vi.mocked(api.procurements).mockResolvedValueOnce({ items: [], total: 0, page: 1, page_size: 10 })
  await wrapper.get('[role=alertdialog]').findAll('button').find(button => button.text() === '确认删除')!.trigger('click'); await flushPromises()
  expect(api.deleteProcurement).toHaveBeenCalledExactlyOnceWith('p-1', 1)
  expect(wrapper.text()).toContain('已删除 1 条采购申请')
  wrapper.unmount()
})

it('selects deletable records across pages and sends their displayed versions as one batch', async () => {
  const wrapper = mount(ProcurementsView, { global: { stubs: { ...global.stubs, Teleport: true } } }); await flushPromises()
  await wrapper.get('input[aria-label="选择本页可删除申请"]').setValue(true)
  await wrapper.findAll('button').find(button => button.text() === '下一页')!.trigger('click'); await flushPromises()
  await wrapper.get('input[aria-label="选择本页可删除申请"]').setValue(true)
  expect(wrapper.get('.procurement-selection-bar').text()).toContain('已选 15 条')
  await wrapper.findAll('button').find(button => button.text().includes('批量删除'))!.trigger('click')
  expect(api.deleteProcurements).not.toHaveBeenCalled()
  vi.mocked(api.deleteProcurements).mockResolvedValue({ deleted_ids: rows.slice(0, 15).map(row => row.id) })
  vi.mocked(api.procurements).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
  await wrapper.get('[role=alertdialog]').findAll('button').find(button => button.text() === '确认删除')!.trigger('click'); await flushPromises()
  expect(api.deleteProcurements).toHaveBeenCalledExactlyOnceWith(rows.slice(0, 15).map(row => ({ id: row.id, version: row.version })))
  expect(wrapper.find('.procurement-selection-bar').exists()).toBe(false)
  wrapper.unmount()
})

it('opens the draft editor and returns cancelled records to draft before editing', async () => {
  const items = [rows[0]!, { ...rows[0]!, id: 'cancelled', status: 'CANCELLED' as const }]
  vi.mocked(api.procurements).mockResolvedValue({ items, total: 2, page: 1, page_size: 10 })
  const wrapper = mount(ProcurementsView, { global: { stubs: { ...global.stubs, Teleport: true } } }); await flushPromises()
  await wrapper.findAll('tbody tr')[0]!.findAll('button').find(button => button.text() === '编辑')!.trigger('click')
  expect(push).toHaveBeenCalledWith('/procurements/p-1?edit=1')
  await wrapper.findAll('tbody tr')[1]!.findAll('button').find(button => button.text() === '编辑')!.trigger('click')
  expect(api.reopenProcurement).not.toHaveBeenCalled()
  vi.mocked(api.reopenProcurement).mockResolvedValue({ ...items[1]!, status: 'DRAFT', version: 2 })
  await wrapper.get('[role=alertdialog]').findAll('button').find(button => button.text() === '转回草稿')!.trigger('click'); await flushPromises()
  expect(api.reopenProcurement).toHaveBeenCalledExactlyOnceWith('cancelled', 1)
  expect(push).toHaveBeenCalledWith('/procurements/cancelled?edit=1')
  wrapper.unmount()
})
