import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { auth } from '../auth/store'
import ForgotPasswordView from './ForgotPasswordView.vue'

vi.mock('../api/client', () => ({ ApiError: class extends Error {}, api: { requestPasswordReset: vi.fn(), resetPassword: vi.fn() } }))
vi.mock('../auth/store', () => ({ auth: { clearSession: vi.fn() } }))
beforeEach(() => { vi.clearAllMocks(); localStorage.clear() })

it('submits only an account name and explains administrator verification', async () => {
  vi.mocked(api.requestPasswordReset).mockResolvedValue({ message: '请联系管理员核验身份并领取一次性重置码' })
  const wrapper = mount(ForgotPasswordView, { global: { stubs: { RouterLink: true } } })
  await wrapper.get('input[autocomplete=username]').setValue(' employee ')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.requestPasswordReset).toHaveBeenCalledWith('employee')
  expect(wrapper.get('[role=status]').text()).toContain('管理员核验身份')
  wrapper.unmount()
})

it('requires matching passwords and returns to normal login after reset', async () => {
  const wrapper = mount(ForgotPasswordView, { global: { stubs: { RouterLink: true } } })
  await wrapper.findAll('button').find(button => button.text() === '已有重置码')!.trigger('click')
  await wrapper.get('input[autocomplete=username]').setValue('employee')
  await wrapper.get('input[autocomplete=one-time-code]').setValue('one-time-code')
  const passwords = wrapper.findAll('input[autocomplete=new-password]')
  await passwords[0]!.setValue('NewPrivatePass123!'); await passwords[1]!.setValue('MismatchPass123!')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.resetPassword).not.toHaveBeenCalled()
  expect(wrapper.get('[role=alert]').text()).toContain('不一致')
  await passwords[1]!.setValue('NewPrivatePass123!')
  vi.mocked(api.resetPassword).mockResolvedValue({ message: '密码已重置，请重新登录。' })
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.resetPassword).toHaveBeenCalledWith('employee', 'one-time-code', 'NewPrivatePass123!')
  expect(auth.clearSession).toHaveBeenCalledOnce()
  expect(wrapper.get('[role=status]').text()).toContain('请重新登录')
  wrapper.unmount()
})
