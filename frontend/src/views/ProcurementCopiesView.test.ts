import { mount, flushPromises } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { apiRequest } from '../api/client'
import ProcurementCopiesView from './ProcurementCopiesView.vue'
const push = vi.fn()
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('../api/client', async original => ({ ...await original<typeof import('../api/client')>(), apiRequest: vi.fn() }))
const copy = { id: 'copy', request_id: 'request', title: 'TEST 打印机采购', requester_name: '张晨', total_budget: '35000.00', status: 'APPROVED', created_at: '2026-11-25T01:00:00Z', read_at: null }
beforeEach(() => { vi.clearAllMocks(); vi.mocked(apiRequest).mockImplementation(async path => path.endsWith('/read') ? { id: 'copy' } : { items: [copy], total: 1, page: 1, page_size: 10 }) })
it('shows an internal receipt and marks it read before opening the procurement report', async () => {
 const wrapper = mount(ProcurementCopiesView); await flushPromises()
 expect(wrapper.text()).toContain('TEST 打印机采购'); expect(wrapper.text()).toContain('未读')
 await wrapper.findAll('button').find(b => b.text() === '查看申请与报告')!.trigger('click'); await flushPromises()
 expect(apiRequest).toHaveBeenCalledWith('/procurement-copies/copy/read', { method: 'POST' })
 expect(push).toHaveBeenCalledWith('/procurements/request'); wrapper.unmount()
})
it('preserves the inbox and shows an error if a source cannot be opened', async () => {
 const wrapper = mount(ProcurementCopiesView); await flushPromises()
 vi.mocked(apiRequest).mockRejectedValueOnce(new Error('network'))
 await wrapper.findAll('button').find(b => b.text() === '查看申请与报告')!.trigger('click'); await flushPromises()
 expect(push).not.toHaveBeenCalled(); expect(wrapper.get('[role=alert]').text()).toContain('暂时无法打开'); expect(wrapper.text()).toContain(copy.title); wrapper.unmount()
})
it('filters unread receipts and resets pagination', async () => {
 const wrapper = mount(ProcurementCopiesView); await flushPromises()
 await wrapper.get('input[type=checkbox]').setValue(true); await flushPromises()
 expect(apiRequest).toHaveBeenLastCalledWith('/procurement-copies?page=1&page_size=10&unread_only=true'); wrapper.unmount()
})
