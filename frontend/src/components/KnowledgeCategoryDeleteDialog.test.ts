import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import type { KnowledgeCategory } from '../api/types'
import KnowledgeCategoryDeleteDialog from './KnowledgeCategoryDeleteDialog.vue'

vi.mock('../api/client', () => ({ ApiError: class extends Error {}, api: { deleteKnowledgeCategory: vi.fn() } }))
const target: KnowledgeCategory = { id: 'own', name: '我的分类', parent_id: null, created_by: 'employee', is_system: false }
const showModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const close = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
beforeEach(() => {
  vi.clearAllMocks()
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value: vi.fn(function (this: HTMLDialogElement) { this.open = true }) })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', { configurable: true, value: vi.fn(function (this: HTMLDialogElement) { this.open = false }) })
})
afterEach(() => {
  if (showModal) Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModal)
  else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  if (close) Object.defineProperty(HTMLDialogElement.prototype, 'close', close)
  else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
})

it('requires explicit confirmation and allows cancelling without sending a deletion', async () => {
  const wrapper = mount(KnowledgeCategoryDeleteDialog, { props: { target, parentName: '' } })
  await flushPromises()
  expect(wrapper.get<HTMLDialogElement>('dialog').element.open).toBe(true)
  expect(wrapper.text()).toContain('知识库和文档会保留')
  expect(wrapper.text()).toContain('“通用资料”')
  expect(api.deleteKnowledgeCategory).not.toHaveBeenCalled()
  await wrapper.findAll('button').find(button => button.text() === '取消')!.trigger('click')
  expect(wrapper.emitted('close')).toHaveLength(1)
  expect(api.deleteKnowledgeCategory).not.toHaveBeenCalled()
  await wrapper.setProps({ target: null }); await flushPromises()
  expect(wrapper.get<HTMLDialogElement>('dialog').element.open).toBe(false)
  await wrapper.setProps({ target }); await flushPromises()
  vi.mocked(api.deleteKnowledgeCategory).mockResolvedValue(undefined)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.deleteKnowledgeCategory).toHaveBeenCalledExactlyOnceWith('own')
  expect(wrapper.emitted('deleted')).toEqual([[target]])
  wrapper.unmount()
})

it('keeps errors in the confirmation dialog and lets the user retry', async () => {
  const nested = { ...target, parent_id: 'parent' }
  const wrapper = mount(KnowledgeCategoryDeleteDialog, { props: { target: nested, parentName: '研发材料类' } })
  await flushPromises()
  expect(wrapper.text()).toContain('上级分类《研发材料类》')
  vi.mocked(api.deleteKnowledgeCategory).mockRejectedValueOnce(new Error('offline'))
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('分类删除失败')
  expect(wrapper.get<HTMLDialogElement>('dialog').element.open).toBe(true)
  expect(wrapper.emitted('deleted')).toBeUndefined()
  vi.mocked(api.deleteKnowledgeCategory).mockResolvedValue(undefined)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(wrapper.emitted('deleted')).toEqual([[nested]])
  wrapper.unmount()
})

it('prevents duplicate deletion and dismissal while the request is pending', async () => {
  let finish!: () => void
  vi.mocked(api.deleteKnowledgeCategory).mockImplementation(() => new Promise(resolve => { finish = () => resolve(undefined) }))
  const wrapper = mount(KnowledgeCategoryDeleteDialog, { props: { target, parentName: '' } })
  await flushPromises()
  await wrapper.get('form').trigger('submit')
  await wrapper.get('form').trigger('submit')
  await wrapper.get('dialog').trigger('cancel')
  expect(wrapper.emitted('close')).toBeUndefined()
  expect(api.deleteKnowledgeCategory).toHaveBeenCalledTimes(1)
  expect(wrapper.findAll('button').every(button => button.attributes('disabled') !== undefined)).toBe(true)
  finish(); await flushPromises()
  expect(wrapper.emitted('deleted')).toEqual([[target]])
  wrapper.unmount()
})
