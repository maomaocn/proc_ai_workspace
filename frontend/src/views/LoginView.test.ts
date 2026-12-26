import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, expect, it, vi } from "vitest"
import { auth } from "../auth/store"
import LoginView from "./LoginView.vue"
import { rememberUsername } from '../auth/session'

vi.mock("../auth/store", () => ({ auth: { state: { loading: false }, login: vi.fn().mockResolvedValue(undefined) } }))
vi.mock("vue-router", () => ({ useRoute: () => ({ query: {} }), useRouter: () => ({ replace: vi.fn() }) }))
beforeEach(() => { vi.clearAllMocks(); localStorage.clear(); sessionStorage.clear() })

it("toggles repeatedly without changing the password or submitting the login form", async () => {
  const wrapper = mount(LoginView)
  await wrapper.find('input[autocomplete="username"]').setValue(" employee ")
  const password = wrapper.get<HTMLInputElement>("#login-password")
  await password.setValue("SamplePass123!")
  const toggle = wrapper.get("button.password-visibility-button")
  expect(password.attributes("type")).toBe("password")
  expect(toggle.attributes("type")).toBe("button")
  for (const visible of [true, false, true]) {
    await toggle.trigger("click")
    expect(password.attributes("type")).toBe(visible ? "text" : "password")
    expect(toggle.attributes("aria-label")).toBe(visible ? "隐藏密码" : "显示密码")
    expect(toggle.attributes("aria-pressed")).toBe(String(visible))
    expect(password.element.value).toBe("SamplePass123!")
  }
  expect(auth.login).not.toHaveBeenCalled()
  await wrapper.get("form").trigger("submit")
  await flushPromises()
  expect(auth.login).toHaveBeenCalledWith("employee", "SamplePass123!", false)
  wrapper.unmount()
})

it('restores only the remembered account and passes the consent choice to login', async () => {
  rememberUsername('employee')
  const wrapper = mount(LoginView, { global: { stubs: { RouterLink: true } } })
  expect(wrapper.get<HTMLInputElement>('input[autocomplete=username]').element.value).toBe('employee')
  expect(wrapper.get<HTMLInputElement>('#login-password').element.value).toBe('')
  expect(wrapper.get<HTMLInputElement>('input[type=checkbox]').element.checked).toBe(true)
  await wrapper.get('#login-password').setValue('PrivatePass123!')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(auth.login).toHaveBeenCalledWith('employee', 'PrivatePass123!', true)
  expect(JSON.stringify(localStorage)).not.toContain('PrivatePass123!')
  await wrapper.get('input[type=checkbox]').setValue(false)
  expect(localStorage.getItem('eah_remembered_username')).toBeNull()
  wrapper.unmount()
})
