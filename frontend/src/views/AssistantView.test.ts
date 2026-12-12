import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, expect, it, vi } from "vitest"
import { createMemoryHistory, createRouter } from "vue-router"

import { api } from "../api/client"
import type { AgentEvent, ChatMessage, ChatSession, ChatTurn, Page } from "../api/types"
import AssistantView from "./AssistantView.vue"
import { categories, libraries, conversation } from "../components/knowledgeFixtures"

vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error {},
  api: { confirmIntent: vi.fn(), confirmProgress: vi.fn(), sessions: vi.fn(), moveSessions: vi.fn(), deleteSessions: vi.fn(), messages: vi.fn(), sendMessage: vi.fn(), agentRunEvents: vi.fn(), sessionProcurements: vi.fn(), createSession: vi.fn(), updateSession: vi.fn(), knowledgeCategories: vi.fn().mockResolvedValue([]), knowledgeCollections: vi.fn().mockResolvedValue([]) },
}))

beforeEach(() => {
  localStorage.removeItem('eah.layout.conversationsCollapsed')
  vi.clearAllMocks()
  vi.mocked(api.knowledgeCategories).mockResolvedValue([])
  vi.mocked(api.knowledgeCollections).mockResolvedValue([])
  vi.mocked(api.messages).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 100 })
  vi.mocked(api.agentRunEvents).mockResolvedValue([])
  vi.mocked(api.sessionProcurements).mockResolvedValue([])
})

const historyRows: ChatSession[] = ['a', 'b', 'c'].map((id, index) => ({
  id, owner_id: 'u1', title: `会话${id}`, archived_at: null, sort_position: index,
  created_at: '2026-11-21T00:00:00Z', updated_at: '2026-11-21T00:00:00Z',
}))
async function mountHistory(active = 'a', rows = historyRows) {
  vi.mocked(api.sessions).mockResolvedValue({ items: rows, total: rows.length, page: 1, page_size: 100 })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/assistant/:sessionId?', component: AssistantView }] })
  await router.push(`/assistant/${active}`)
  const wrapper = mount(AssistantView, { global: { plugins: [router], stubs: { Teleport: true } } })
  await flushPromises()
  return { wrapper, router }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(complete => { resolve = complete })
  return { promise, resolve }
}

it('shows the first message immediately, then opens its saved route while the reply is pending', async () => {
  const created = deferred<ChatSession>()
  const transcript = deferred<Page<ChatMessage>>()
  const reply = deferred<ChatTurn>()
  const events = deferred<AgentEvent[]>()
  vi.mocked(api.createSession).mockReturnValueOnce(created.promise)
  vi.mocked(api.messages).mockReturnValueOnce(transcript.promise)
  vi.mocked(api.sendMessage).mockReturnValueOnce(reply.promise)
  vi.mocked(api.agentRunEvents).mockReturnValue(events.promise)
  const { wrapper, router } = await mountHistory('', [])
  const text = '采购2台双面打印机，每台预算3500元'
  await wrapper.get('#assistant-input').setValue(text)
  await wrapper.get('.composer').trigger('submit')

  expect(wrapper.find('.chat-is-new').exists()).toBe(false)
  expect(wrapper.find('.assistant-welcome').exists()).toBe(false)
  expect(wrapper.get('.message.user').text()).toContain(text)
  expect(wrapper.get('.message-feed [role=status]').text()).toContain('正在创建会话')
  expect(wrapper.get<HTMLTextAreaElement>('#assistant-input').element.value).toBe('')
  expect(api.createSession).toHaveBeenCalledExactlyOnceWith(text)
  expect(api.sendMessage).not.toHaveBeenCalled()

  created.resolve({ ...historyRows[0]!, id: 'new', title: text })
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/assistant/new')
  expect(wrapper.get('.message.user').text()).toContain(text)
  expect(wrapper.get('.message-feed [role=status]').text()).toContain('采购助手正在处理')
  expect(api.sendMessage).toHaveBeenCalledExactlyOnceWith('new', text)

  const userMessage: ChatMessage = { id: 'user', session_id: 'new', sender: 'USER', status: 'COMPLETED', run_id: 'r1', content: text, created_at: '', payload_json: null }
  const assistantMessage: ChatMessage = { ...userMessage, id: 'reply', sender: 'ASSISTANT', content: '请补充采购用途。' }
  reply.resolve({ run_id: 'r1', user_message: userMessage, assistant_message: assistantMessage, parse_result: null })
  await flushPromises()
  expect(wrapper.get('.message.assistant').text()).toContain('请补充采购用途')
  expect(wrapper.find('.message-feed [role=status]').exists()).toBe(false)
  expect(wrapper.get('#assistant-input').attributes('readonly')).toBeUndefined()
  transcript.resolve({ items: [userMessage], total: 1, page: 1, page_size: 100 })
  await flushPromises()
  expect(wrapper.findAll('.message.user')).toHaveLength(1)
  expect(wrapper.findAll('.message.assistant')).toHaveLength(1)
  events.resolve([])
  wrapper.unmount()
})

it('restores a failed message to its own conversation without losing another draft', async () => {
  let reject!: (error: Error) => void
  vi.mocked(api.sendMessage).mockReturnValueOnce(new Promise((_, fail) => { reject = fail }))
  const { wrapper, router } = await mountHistory()
  await wrapper.get('#assistant-input').setValue('打印机采购')
  await wrapper.get('.composer').trigger('submit')
  expect(wrapper.get('.message.user').text()).toContain('打印机采购')
  await router.push('/assistant/b')
  await flushPromises()
  expect(wrapper.find('.message.user').exists()).toBe(false)
  reject(new Error('offline'))
  await flushPromises()
  await wrapper.get('#assistant-input').setValue('另一个会话的草稿')
  await router.push('/assistant/a')
  await flushPromises()
  expect(wrapper.get<HTMLTextAreaElement>('#assistant-input').element.value).toBe('打印机采购')
  expect(wrapper.find('.message-feed [role=status]').exists()).toBe(false)
  await router.push('/assistant/b')
  await flushPromises()
  expect(wrapper.get<HTMLTextAreaElement>('#assistant-input').element.value).toBe('另一个会话的草稿')
  wrapper.unmount()
})

it('keeps the draft and selected history when collapsing and reopening the conversation list', async () => {
  const { wrapper } = await mountHistory()
  await wrapper.get('#assistant-input').setValue('正在编辑的采购问题')
  await wrapper.get('input[aria-label="选择会话：会话b"]').setValue(true)
  await wrapper.get('button[aria-label="收起会话列表"]').trigger('click')
  expect(wrapper.get('.assistant-layout').classes()).toContain('conversation-collapsed')
  expect(wrapper.get('button[aria-label="展开会话列表"]').attributes('aria-expanded')).toBe('false')
  await wrapper.get('button[aria-label="展开会话列表"]').trigger('click')
  expect(wrapper.get<HTMLInputElement>('input[aria-label="选择会话：会话b"]').element.checked).toBe(true)
  expect(wrapper.get<HTMLTextAreaElement>('#assistant-input').element.value).toBe('正在编辑的采购问题')
  expect(api.deleteSessions).not.toHaveBeenCalled()
  wrapper.unmount()
})

it.each([
  ['UP', '向前移动所选会话'], ['DOWN', '向后移动所选会话'],
  ['TOP', '移动所选会话到首行'], ['BOTTOM', '移动所选会话到底部'],
] as const)('saves %s for selected history without opening another conversation', async (action, label) => {
  const { wrapper, router } = await mountHistory()
  await wrapper.get('input[aria-label="选择会话：会话b"]').setValue(true)
  expect(router.currentRoute.value.params.sessionId).toBe('a')
  const ordered = [historyRows[1]!, historyRows[0]!, historyRows[2]!]
  vi.mocked(api.moveSessions).mockResolvedValue(ordered)
  await wrapper.get(`button[aria-label="${label}"]`).trigger('click'); await flushPromises()
  expect(api.moveSessions).toHaveBeenCalledWith(['b'], action)
  expect(wrapper.findAll('.conversation-row strong').map(row => row.text())).toEqual(['会话b', '会话a', '会话c'])
  expect(wrapper.get<HTMLInputElement>('input[aria-label="选择会话：会话b"]').element.checked).toBe(true)
  expect(router.currentRoute.value.params.sessionId).toBe('a')
  wrapper.unmount()
})

it('supports select all and disables moves at the corresponding boundary', async () => {
  const { wrapper } = await mountHistory()
  expect(wrapper.get('button[aria-label="删除所选会话记录"]').attributes('disabled')).toBeDefined()
  await wrapper.get('input[aria-label="选择会话：会话a"]').setValue(true)
  expect(wrapper.get('button[aria-label="向前移动所选会话"]').attributes('disabled')).toBeDefined()
  expect(wrapper.get('button[aria-label="向后移动所选会话"]').attributes('disabled')).toBeUndefined()
  await wrapper.get('input[aria-label="全选会话记录"]').setValue(true)
  expect(wrapper.findAll('.conversation-row input:checked')).toHaveLength(3)
  expect(wrapper.get('button[aria-label="向后移动所选会话"]').attributes('disabled')).toBeDefined()
  await wrapper.get('input[aria-label="全选会话记录"]').setValue(false)
  expect(wrapper.findAll('.conversation-row input:checked')).toHaveLength(0)
  wrapper.unmount()
})

it('confirms batch deletion and opens the surviving conversation if the active one was deleted', async () => {
  const { wrapper, router } = await mountHistory()
  await wrapper.get('input[aria-label="选择会话：会话a"]').setValue(true)
  await wrapper.get('input[aria-label="选择会话：会话c"]').setValue(true)
  await wrapper.get('button[aria-label="删除所选会话记录"]').trigger('click')
  expect(api.deleteSessions).not.toHaveBeenCalled()
  expect(wrapper.get('[role=alertdialog]').text()).toContain('已关联的采购申请和审批记录保留')
  await wrapper.get('[role=alertdialog]').findAll('button').find(row => row.text() === '取消')!.trigger('click')
  expect(api.deleteSessions).not.toHaveBeenCalled()
  await wrapper.get('button[aria-label="删除所选会话记录"]').trigger('click')
  vi.mocked(api.deleteSessions).mockResolvedValue({ deleted_ids: ['a', 'c'] })
  await wrapper.get('[role=alertdialog]').findAll('button').find(row => row.text() === '删除所选记录')!.trigger('click')
  await flushPromises()
  expect(api.deleteSessions).toHaveBeenCalledWith(['a', 'c'])
  expect(router.currentRoute.value.params.sessionId).toBe('b')
  expect(wrapper.findAll('.conversation-row strong').map(row => row.text())).toEqual(['会话b'])
  expect(wrapper.findAll('.conversation-row input:checked')).toHaveLength(0)
  wrapper.unmount()
})

it('keeps failed deletions selected with the error visible in the confirmation dialog', async () => {
  const { wrapper, router } = await mountHistory()
  await wrapper.get('input[aria-label="选择会话：会话a"]').setValue(true)
  await wrapper.get('button[aria-label="删除所选会话记录"]').trigger('click')
  vi.mocked(api.deleteSessions).mockRejectedValue(new Error('offline'))
  await wrapper.get('[role=alertdialog]').findAll('button').find(row => row.text() === '删除所选记录')!.trigger('click')
  await flushPromises()
  expect(wrapper.get('[role=alertdialog]').text()).toContain('会话删除失败，请重试')
  expect(wrapper.findAll('.conversation-row')).toHaveLength(3)
  expect(router.currentRoute.value.params.sessionId).toBe('a')
  wrapper.unmount()
})

it('returns to a new conversation after deleting the last record', async () => {
  const { wrapper, router } = await mountHistory('a', [historyRows[0]!])
  await wrapper.get('input[aria-label="全选会话记录"]').setValue(true)
  await wrapper.get('button[aria-label="删除所选会话记录"]').trigger('click')
  vi.mocked(api.deleteSessions).mockResolvedValue({ deleted_ids: ['a'] })
  await wrapper.get('[role=alertdialog]').findAll('button').find(row => row.text() === '删除所选记录')!.trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/assistant')
  expect(wrapper.text()).toContain('暂无会话')
  expect(wrapper.text()).toContain('您好，我是您的采购助手小采')
  wrapper.unmount()
})

it('loads every history page so older records can also be selected', async () => {
  const rows = Array.from({ length: 105 }, (_, index) => ({ ...historyRows[0]!, id: `s${index}`, title: `历史${index}` }))
  vi.mocked(api.sessions).mockImplementation(async (page = 1) => ({ items: rows.slice((page - 1) * 100, page * 100), total: 105, page, page_size: 100 }))
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/assistant/:sessionId?', component: AssistantView }] })
  await router.push('/assistant')
  const wrapper = mount(AssistantView, { global: { plugins: [router] } })
  await flushPromises()
  expect(api.sessions).toHaveBeenCalledWith(2)
  expect(wrapper.findAll('.conversation-row')).toHaveLength(105)
  await wrapper.get('input[aria-label="选择会话：历史104"]').setValue(true)
  expect(wrapper.get('button[aria-label="移动所选会话到首行"]').attributes('disabled')).toBeUndefined()
  wrapper.unmount()
})

it("shows an approved procurement on a restored confirmed intent and scopes its parse events", async () => {
  const message: ChatMessage = {
    id: "m1", session_id: "s1", sender: "ASSISTANT", status: "CONFIRMED", run_id: "r1",
    content: "请确认需求", created_at: "2026-11-21T00:00:00Z",
    payload_json: {
      intent: { category: "笔记本", item_description: "研发笔记本", quantity: 10,
        unit_price_limit: "6000.00", total_budget: "60000.00", purpose: "研发设备更换", priority: "NORMAL", notes: null },
      missing_fields: [], follow_up_question: null, requires_confirmation: true, source: "OLLAMA",
      purchase_request_id: "p1",
    },
  }
  vi.mocked(api.sessions).mockResolvedValue({ items: [{ id: "s1", owner_id: "u1", title: "采购需求", archived_at: null, created_at: "", updated_at: "" }], total: 1, page: 1, page_size: 100 })
  vi.mocked(api.messages).mockResolvedValue({ items: [message], total: 1, page: 1, page_size: 100 })
  vi.mocked(api.sessionProcurements).mockResolvedValue([{ id: "p1", status: "APPROVED", version: 3, updated_at: "" }])
  vi.mocked(api.agentRunEvents).mockResolvedValue([{ id: 1, event: "run.completed", data: { run_id: "r1", seq: 1, timestamp: "" } }])
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: "/assistant/:sessionId", component: AssistantView }, { path: "/procurements/:id", component: { template: "<div />" } }] })
  await router.push("/assistant/s1")
  const wrapper = mount(AssistantView, { global: { plugins: [router] } })
  await flushPromises()
  expect(wrapper.text()).toContain("采购申请已批准")
  expect(wrapper.text()).not.toContain("草稿")
  expect(wrapper.text()).not.toContain("尚未提交审批")
  expect(wrapper.text()).toContain("需求解析运行事件")
  expect(wrapper.find('a[href="/procurements/p1"]').text()).toBe("查看采购申请")
  wrapper.unmount()
})

it('restores a progress lookup as a selection card without creating an intent draft', async () => {
  const message: ChatMessage = {
    id: 'lookup', session_id: 'a', sender: 'ASSISTANT', status: 'COMPLETED', run_id: null,
    content: '请选择要查询的采购申请', created_at: '2026-11-30T00:00:00Z',
    payload_json: { kind: 'PROCUREMENT_PROGRESS', progress: { phase: 'SELECT', selection: {
      items: [{ id: 'p1', title: '显示器申请', category: '显示器', quantity: 2, total_budget: '2000.00', created_at: '2026-11-29T00:00:00Z' }],
      total: 1, page: 1, page_size: 10,
    } } },
  }
  vi.mocked(api.messages).mockResolvedValue({ items: [message], total: 1, page: 1, page_size: 100 })
  const { wrapper } = await mountHistory()
  expect(wrapper.find('[aria-label="采购申请进度"]').exists()).toBe(true)
  expect(wrapper.text()).toContain('显示器申请')
  expect(wrapper.find('.intent-form').exists()).toBe(false)
  expect(wrapper.get('details').attributes('open')).toBeUndefined()
  expect(wrapper.get('summary').text()).toContain('查询进度无需选择知识库')
  expect(api.confirmIntent).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('keeps a progress choice consumed after appending its result and restoring the conversation', async () => {
  const purchase = { id: 'p1', title: '显示器申请', category: '显示器', quantity: 2, total_budget: '2000.00', created_at: '2026-11-29T00:00:00Z' }
  const source: ChatMessage = { id: 'lookup', session_id: 'a', sender: 'ASSISTANT', status: 'COMPLETED', run_id: null, content: '请选择申请', created_at: '', payload_json: { kind: 'PROCUREMENT_PROGRESS', progress: { phase: 'SELECT', selection: { items: [purchase], total: 1, page: 1, page_size: 10 } } } }
  const locked: ChatMessage = { ...source, status: 'CONFIRMED', payload_json: { ...source.payload_json, progress: { ...source.payload_json!.progress!, selected_requests: [purchase], selection_confirmed_at: '2026-11-30T01:00:00Z' } } }
  const turn: ChatTurn = { run_id: 'result-run', source_message: locked, parse_result: null, user_message: { ...source, id: 'confirmation', sender: 'USER', payload_json: null }, assistant_message: { ...source, id: 'report', content: '已查询进度', payload_json: { kind: 'PROCUREMENT_PROGRESS', progress: { phase: 'REPORT', source_message_id: source.id, reports: [], reminders: [], queried_at: '2026-11-30T01:00:00Z' } } } }
  vi.mocked(api.messages).mockResolvedValue({ items: [source], total: 1, page: 1, page_size: 100 })
  vi.mocked(api.confirmProgress).mockResolvedValue(turn)
  vi.mocked(api.agentRunEvents).mockResolvedValue([])
  const { wrapper } = await mountHistory()
  await wrapper.get('input[aria-label="查询申请：显示器申请"]').setValue(true)
  await wrapper.findAll('button').find(row => row.text() === '确认并查询进度')!.trigger('click'); await flushPromises()
  expect(wrapper.findAll('.progress-card')).toHaveLength(2)
  expect(wrapper.get('.progress-card').text()).toContain('已提交查询')
  expect(wrapper.find('input[aria-label="查询申请：显示器申请"]').exists()).toBe(false)
  wrapper.unmount()
  vi.mocked(api.messages).mockResolvedValue({ items: [locked, turn.user_message, turn.assistant_message], total: 3, page: 1, page_size: 100 })
  const restored = await mountHistory()
  expect(restored.wrapper.get('.progress-card').text()).toContain('已提交查询')
  expect(restored.wrapper.findAll('button').some(row => row.text() === '确认并查询进度')).toBe(false)
  expect(api.confirmProgress).toHaveBeenCalledTimes(1)
  restored.wrapper.unmount()
})

it('does not create a procurement with missing purpose, then replaces the card after successful confirmation', async () => {
  const intent = { category: '打印机', item_description: null, quantity: 10, unit_price_limit: '3500.00', total_budget: '35000.00', purpose: null, priority: 'NORMAL' as const, notes: null }
  const message: ChatMessage = { id: 'printer-message', session_id: 'a', sender: 'ASSISTANT', status: 'COMPLETED', run_id: null, content: '请补充采购用途。', created_at: '', payload_json: { intent, missing_fields: ['purpose'], follow_up_question: '请补充采购用途。', requires_confirmation: true, source: 'OLLAMA' } }
  vi.mocked(api.messages).mockResolvedValue({ items: [message], total: 1, page: 1, page_size: 100 })
  const { wrapper } = await mountHistory()
  await wrapper.get('.intent-form').trigger('submit'); await flushPromises()
  expect(api.confirmIntent).not.toHaveBeenCalled()
  expect(wrapper.get('.intent-confirmation-help').text()).toContain('确认未完成')
  const confirmed = { ...intent, purpose: '公司日常办公打印', max_delivery_workdays: 5 }
  vi.mocked(api.confirmIntent).mockResolvedValue({ message: { ...message, status: 'CONFIRMED', payload_json: { ...message.payload_json!, confirmed_intent: confirmed, purchase_request_id: 'printer-order' } }, confirmed_intent: confirmed, purchase_request_id: 'printer-order', purchase_request_created: true })
  vi.mocked(api.sessionProcurements).mockResolvedValue([{ id: 'printer-order', status: 'DRAFT', version: 0, updated_at: '' }])
  await wrapper.get('[data-intent-field=purpose]').setValue(confirmed.purpose)
  await wrapper.get('[data-intent-field=max_delivery_workdays]').setValue('5')
  await wrapper.get('.intent-form').trigger('submit'); await flushPromises()
  expect(api.confirmIntent).toHaveBeenCalledExactlyOnceWith('printer-message', confirmed)
  expect(wrapper.get('.intent-card-header').text()).toContain('需求已确认')
  expect(wrapper.text()).toContain('采购申请已生成，尚未提交审批')
  expect(wrapper.get('a[href="/procurements/printer-order"]').text()).toBe('查看采购申请')
  expect(wrapper.find('.intent-form button[type=submit]').exists()).toBe(false)
  wrapper.unmount()
})

it('shows confirmation request failures in the affected card and supports retry', async () => {
  const intent = { category: '打印机', item_description: null, quantity: 10, unit_price_limit: '3500.00', total_budget: '35000.00', purpose: '办公打印', priority: 'NORMAL' as const, notes: null }
  const message: ChatMessage = { id: 'printer-message', session_id: 'a', sender: 'ASSISTANT', status: 'COMPLETED', run_id: null, content: '请确认需求。', created_at: '', payload_json: { intent, missing_fields: [], follow_up_question: null, requires_confirmation: true, source: 'OLLAMA' } }
  vi.mocked(api.messages).mockResolvedValue({ items: [message], total: 1, page: 1, page_size: 100 })
  vi.mocked(api.confirmIntent).mockRejectedValueOnce(new Error('offline'))
  const { wrapper } = await mountHistory()
  await wrapper.get('.intent-form').trigger('submit'); await flushPromises()
  expect(wrapper.get('.intent-confirmation-help [role=alert]').text()).toContain('采购需求确认失败')
  expect(wrapper.get('.intent-card-header').text()).not.toContain('需求已确认')
  vi.mocked(api.confirmIntent).mockResolvedValue({ message: { ...message, status: 'CONFIRMED', payload_json: { ...message.payload_json!, confirmed_intent: intent, purchase_request_id: 'p1' } }, confirmed_intent: intent, purchase_request_id: 'p1', purchase_request_created: true })
  await wrapper.get('.intent-form').trigger('submit'); await flushPromises()
  expect(api.confirmIntent).toHaveBeenCalledTimes(2)
  expect(wrapper.get('.intent-card-header').text()).toContain('需求已确认')
  expect(wrapper.find('.intent-confirmation-help').exists()).toBe(false)
  wrapper.unmount()
})


it("greets a new conversation and saves category plus explicit all/none scope to that session", async () => {
  vi.mocked(api.sessions).mockResolvedValue({ items: [], page:1,page_size:100,total:0 })
  vi.mocked(api.messages).mockResolvedValue({ items: [], page:1,page_size:100,total:0 })
  vi.mocked(api.sessionProcurements).mockResolvedValue([])
  vi.mocked(api.knowledgeCategories).mockResolvedValue(categories)
  vi.mocked(api.knowledgeCollections).mockResolvedValue(libraries)
  let saved = { ...conversation, knowledge_category_id: null as string | null }
  vi.mocked(api.createSession).mockResolvedValue(saved)
  vi.mocked(api.updateSession).mockImplementation(async (_id, change) => {
    saved = { ...saved, ...change }
    return saved
  })
  const router = createRouter({ history:createMemoryHistory(), routes:[{ path:"/assistant/:sessionId?",component:AssistantView }] })
  await router.push("/assistant")
  const wrapper = mount(AssistantView,{ global:{ plugins:[router] } })
  await flushPromises()
  expect(wrapper.text()).toContain("您好，我是您的采购助手小采，有什么可以帮您")
  await wrapper.get('button[aria-label="新建会话"]').trigger('click')
  await flushPromises()
  await wrapper.findAll('.chat-category-choices button').find(b => b.text().includes('研发材料类') && !b.text().includes('自定义'))!.trigger('click')
  await flushPromises()
  expect(api.updateSession).toHaveBeenLastCalledWith('session-1', { knowledge_category_id:'research',knowledge_collection_ids:[] })
  await wrapper.findAll('button').find(b => b.text().includes('全选当前分类'))!.trigger('click')
  await flushPromises()
  expect(api.updateSession).toHaveBeenLastCalledWith('session-1', { knowledge_category_id:'research',knowledge_collection_ids:['a','b'] })
  expect(wrapper.findAll('.chat-knowledge-options input:checked')).toHaveLength(2)
  await wrapper.findAll('button').find(b => b.text()==='全不选')!.trigger('click')
  await flushPromises()
  expect(api.updateSession).toHaveBeenLastCalledWith('session-1', { knowledge_category_id:'research',knowledge_collection_ids:[] })
  wrapper.unmount()
})
