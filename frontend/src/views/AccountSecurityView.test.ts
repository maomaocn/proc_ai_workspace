import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import type { PasswordResetRequest, User } from '../api/types'
import AccountSecurityView from './AccountSecurityView.vue'

vi.mock('../auth/store', () => ({ auth: { user: { value: { id: 'admin' } } } }))
vi.mock('../api/client', () => ({ ApiError: class extends Error {}, api: { users: vi.fn(), passwordResetRequests: vi.fn(), setCategoryPermission: vi.fn(), decidePasswordReset: vi.fn() } }))
const employee: User = { id: 'employee', username: 'employee', department: { id: 'd1', name: '研发部' }, roles: ['EMPLOYEE'], is_active: true, created_at: '', can_manage_knowledge_categories: false }
const request: PasswordResetRequest = { id: 'r1', user_id: 'employee', username: 'employee', status: 'PENDING', expires_at: new Date(Date.now() + 86400000).toISOString(), created_at: '', review_comment: null, reviewer_id: null }
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.users).mockResolvedValue({ items: [{ ...employee }, { ...employee, id: 'admin', username: 'admin', roles: ['ADMIN'] }], total: 2, page: 1, page_size: 100 })
  vi.mocked(api.passwordResetRequests).mockResolvedValue([request])
})

it('explicitly grants category management to an employee while role permissions remain read only', async () => {
  const wrapper = mount(AccountSecurityView); await flushPromises()
  expect(wrapper.get('input[aria-label="admin 的分类管理权限"]').attributes('disabled')).toBeDefined()
  vi.mocked(api.setCategoryPermission).mockResolvedValue({ ...employee, can_manage_knowledge_categories: true })
  await wrapper.get('input[aria-label="employee 的分类管理权限"]').setValue(true); await flushPromises()
  expect(api.setCategoryPermission).toHaveBeenCalledWith('employee', true)
  expect(wrapper.get<HTMLInputElement>('input[aria-label="employee 的分类管理权限"]').element.checked).toBe(true)
  wrapper.unmount()
})

it('requires verified identity and a comment before issuing a one-time reset code', async () => {
  const wrapper = mount(AccountSecurityView); await flushPromises()
  await wrapper.findAll('button').find(button => button.text() === '核验申请')!.trigger('click')
  const form = wrapper.get('form')
  expect(form.get('button[type=submit]').attributes('disabled')).toBeDefined()
  await form.get('textarea').setValue('已当面核验账号本人')
  await form.get('input[type=checkbox]').setValue(true)
  vi.mocked(api.decidePasswordReset).mockResolvedValue({ request: { ...request, status: 'ISSUED' }, reset_code: 'single-use-test-code' })
  vi.mocked(api.passwordResetRequests).mockResolvedValue([{ ...request, status: 'ISSUED' }])
  await form.trigger('submit'); await flushPromises()
  expect(api.decidePasswordReset).toHaveBeenCalledWith('r1', 'ISSUE', true, '已当面核验账号本人')
  expect(wrapper.get('.reset-code-result').text()).toContain('single-use-test-code')
  await wrapper.findAll('button').find(button => button.text() === '我已记录，隐藏重置码')!.trigger('click')
  expect(wrapper.find('.reset-code-result').exists()).toBe(false)
  wrapper.unmount()
})

it('rolls a permission checkbox back if the server rejects the change', async () => {
  const wrapper = mount(AccountSecurityView); await flushPromises()
  vi.mocked(api.setCategoryPermission).mockRejectedValue(new Error('offline'))
  await wrapper.get('input[aria-label="employee 的分类管理权限"]').setValue(true); await flushPromises()
  expect(wrapper.get<HTMLInputElement>('input[aria-label="employee 的分类管理权限"]').element.checked).toBe(false)
  expect(wrapper.get('[role=alert]').text()).toContain('授权更新失败')
  wrapper.unmount()
})
