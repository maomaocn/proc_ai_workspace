import { flushPromises, mount } from "@vue/test-utils"
import { expect, it, vi } from "vitest"
import { api } from "../api/client"
import KnowledgeScopePicker from "./KnowledgeScopePicker.vue"
import { categories, conversation, libraries } from "./knowledgeFixtures"
vi.mock("../api/client", () => ({ ApiError: class extends Error {}, api: { knowledgeCategories: vi.fn(), knowledgeCollections: vi.fn() } }))
it("filters parent categories including descendants and emits explicit all/none selection", async () => {
  vi.mocked(api.knowledgeCategories).mockResolvedValue(categories)
  vi.mocked(api.knowledgeCollections).mockResolvedValue(libraries)
  const wrapper = mount(KnowledgeScopePicker, { props: { session: conversation, busy: false } })
  await flushPromises()
  expect(wrapper.text()).toContain("我的耗材资料")
  expect(wrapper.text()).toContain("公共研发资料")
  expect(wrapper.findAll('.chat-knowledge-options label').map(row => row.text()).join()).not.toContain("公共办公资料")
  expect(wrapper.text()).toContain("自定义 · 研发材料类01")
  await wrapper.findAll('button').find(b => b.text().includes('全选当前分类'))!.trigger('click')
  expect(wrapper.emitted('change')?.slice(-1)[0]).toEqual([{ knowledge_category_id: 'research', knowledge_collection_ids: ['a', 'b'] }])
  await wrapper.setProps({ session: { ...conversation, knowledge_collection_ids: ['a','b'] } })
  expect(wrapper.findAll('input:checked')).toHaveLength(2)
  await wrapper.findAll('button').find(b => b.text() === '全不选')!.trigger('click')
  expect(wrapper.emitted('change')?.slice(-1)[0]).toEqual([{ knowledge_category_id: 'research', knowledge_collection_ids: [] }])
  await wrapper.findAll('button').find(b => b.text().includes('办公用品类'))!.trigger('click')
  expect(wrapper.emitted('change')?.slice(-1)[0]).toEqual([{ knowledge_category_id: 'office', knowledge_collection_ids: [] }])
  await wrapper.setProps({ session: { ...conversation, knowledge_category_id: 'office', knowledge_collection_ids: [] } })
  expect(wrapper.findAll('.chat-knowledge-options label')).toHaveLength(1)
  expect(wrapper.find('.chat-knowledge-options').text()).toContain('公共办公资料')
  wrapper.unmount()
})
