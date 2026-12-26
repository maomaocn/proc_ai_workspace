import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ref } from "vue"

import { api } from "../api/client"
import KnowledgeView from "./KnowledgeView.vue"

vi.mock("../auth/store", () => ({ auth: { user: ref({ id: 'admin', roles: ["ADMIN"] }) } }))
vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error {
    constructor(message: string, public readonly status: number) { super(message) }
  },
  api: {
    knowledgeCategories: vi.fn(), knowledgePublications: vi.fn(), knowledgeChangeRequests: vi.fn(),
    knowledgeEvents: vi.fn(),
    knowledgeConfiguration: vi.fn(), knowledgeCollections: vi.fn(), knowledgeDocuments: vi.fn(),
    knowledgeDocumentGuide: vi.fn(), searchKnowledge: vi.fn(),
    uploadKnowledgeDocuments: vi.fn(), createKnowledgeCollection: vi.fn(), deleteKnowledgeDocument: vi.fn(),
  },
}))

const configuration = {
  model_provider: "ollama", chat_model: "qwen2.5:7b", embedding_provider: "ollama",
  embedding_model: "qwen3-embedding:0.6b", default_index_settings: {
    split_mode: "recursive" as const, chunk_size: 700, chunk_overlap: 100, semantic_threshold: 0.65,
  }, max_upload_files: 20, max_file_bytes: 20971520, max_batch_bytes: 104857600,
  split_modes: ["recursive" as const],
}

const collection = { id: "kb-1", name: "采购制度", created_by: 'admin', effective_permission: "ADMIN" as const,
  visibility: "INTERNAL" as const, document_count: 0, created_at: "", updated_at: "" }
const page = { items: [], page: 1, page_size: 100, total: 0 }

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.knowledgeCategories).mockResolvedValue([])
  vi.mocked(api.knowledgePublications).mockResolvedValue([])
  vi.mocked(api.knowledgeChangeRequests).mockResolvedValue([])
  vi.mocked(api.knowledgeEvents).mockRejectedValue(new Error("stream offline"))
  vi.mocked(api.knowledgeConfiguration).mockResolvedValue(configuration)
  vi.mocked(api.knowledgeCollections).mockResolvedValue([collection])
  vi.mocked(api.knowledgeDocuments).mockResolvedValue(page)
})
afterEach(() => vi.useRealTimers())

describe("knowledge batch uploads", () => {
  it("expands a document and carries a topic into the current library search", async () => {
    const doc = {
      id: "doc-guide", collection_id: "kb-1", filename: "采购规则.md", sha256: "hash", mime_type: "text/markdown",
      size_bytes: 128, status: "READY" as const, uploaded_by: "admin", uploader: { id: "admin", username: "admin" },
      index_version: 1, error_code: null, chunk_count: 2, index_settings: configuration.default_index_settings,
      index_stage: "READY", index_progress: 100, index_stats: {}, embedding_profile: "ollama:bge-m3", requires_reindex: false, created_at: "", updated_at: "",
    }
    vi.mocked(api.knowledgeDocuments).mockResolvedValue({ ...page, items: [doc] })
    vi.mocked(api.knowledgeDocumentGuide).mockResolvedValue({ document_id: doc.id, filename: doc.filename,
      index_version: 1, mode: "HEADINGS", overview: "核对耗材预算与库存", total_entries: 1, truncated: false, source: "INDEXED_TEXT",
      entries: [{ title: "耗材预算核对", level: 1, page_number: 2, chunk_id: "ch-1", chunk_index: 0, excerpt: "核对耗材预算" }],
    })
    vi.mocked(api.searchKnowledge).mockResolvedValue({ hits: [], answer: "当前知识库未检索到足够依据。", source: "MOCK", has_sufficient_evidence: false })
    const wrapper = mount(KnowledgeView, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    expect(api.knowledgeDocumentGuide).not.toHaveBeenCalled()
    await wrapper.get("button.document-name").trigger("click")
    await flushPromises()
    expect(api.knowledgeDocumentGuide).toHaveBeenCalledWith("doc-guide")
    wrapper.get<HTMLTextAreaElement>("#knowledge-query").element.scrollIntoView = vi.fn()
    await wrapper.get(".document-guide-entries button").trigger("click")
    expect(wrapper.get<HTMLTextAreaElement>("#knowledge-query").element.value).toBe("耗材预算核对")
    expect(api.searchKnowledge).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain("范围为当前知识库的全部文档")
    await wrapper.get("form.knowledge-search-form").trigger("submit")
    await flushPromises()
    expect(api.searchKnowledge).toHaveBeenCalledWith("kb-1", "耗材预算核对", 5)
    await wrapper.get("button.document-name").trigger("click")
    expect(wrapper.find(".document-guide").exists()).toBe(false)
    wrapper.unmount()
  })

  it("sends all selected files and split settings, and shows individual errors", async () => {
    vi.mocked(api.uploadKnowledgeDocuments).mockResolvedValue({ accepted: 1, rejected: 1, items: [
      { filename: "a.md", document: null, error_code: null, message: null },
      { filename: "b.md", document: null, error_code: "STATE_CONFLICT", message: "相同内容的文档已存在" },
    ] })
    const wrapper = mount(KnowledgeView, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    const files = [new File(["a"], "a.md"), new File(["b"], "b.md")]
    const input = wrapper.find<HTMLInputElement>("input[type=file]")
    Object.defineProperty(input.element, "files", { value: files, configurable: true })
    await input.trigger("change")
    await wrapper.find("fieldset select").setValue("paragraph")
    await wrapper.find("form.batch-upload").trigger("submit")
    await flushPromises()
    expect(api.uploadKnowledgeDocuments).toHaveBeenCalledWith("kb-1", files, expect.objectContaining({ split_mode: "paragraph" }))
    expect(wrapper.text()).toContain("1 份文档已加入后台处理队列")
    expect(wrapper.text()).toContain("b.md：相同内容的文档已存在")
    expect(wrapper.text()).toContain("本地 Ollama")
    wrapper.unmount()
  })

  it("rejects file count overflow before sending the request", async () => {
    vi.mocked(api.knowledgeConfiguration).mockResolvedValue({ ...configuration, max_upload_files: 1 })
    const wrapper = mount(KnowledgeView, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    const input = wrapper.find<HTMLInputElement>("input[type=file]")
    Object.defineProperty(input.element, "files", { value: [new File(["a"], "a.md"), new File(["b"], "b.md")] })
    await input.trigger("change")
    await wrapper.find("form.batch-upload").trigger("submit")
    expect(api.uploadKnowledgeDocuments).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain("每批最多 1 个文件")
    wrapper.unmount()
  })

  it("updates live progress before connection close and suppresses fallback polling", async () => {
    vi.useFakeTimers()
    const queued = {
      id: "doc-live", collection_id: "kb-1", filename: "live.md", sha256: "hash", mime_type: "text/markdown",
      size_bytes: 1, status: "PENDING" as const, uploaded_by: "admin", uploader: { id: "admin", username: "admin" },
      index_version: 1, error_code: null, chunk_count: 0, index_settings: configuration.default_index_settings,
      index_stage: "QUEUED", index_progress: 0, index_stats: {}, embedding_profile: null, requires_reindex: false, created_at: "", updated_at: "",
    }
    vi.mocked(api.knowledgeDocuments).mockResolvedValue({ ...page, items: [queued] })
    let options!: Parameters<typeof api.knowledgeEvents>[1]
    vi.mocked(api.knowledgeEvents).mockImplementation((_id, value) => {
      options = value
      options.onOpen?.()
      return new Promise(resolve => { options.signal.addEventListener("abort", () => resolve(), { once: true }) })
    })
    const wrapper = mount(KnowledgeView, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    const before = vi.mocked(api.knowledgeDocuments).mock.calls.length
    await vi.advanceTimersByTimeAsync(1600)
    expect(vi.mocked(api.knowledgeDocuments).mock.calls.length).toBe(before)
    options.onEvent({ id: "progress-1", event: "progress", data: JSON.stringify({ collection_id: "kb-1", documents: [{
      ...queued, status: "INDEXING", index_stage: "EMBEDDING", index_progress: 40,
      index_stats: { total_chunks: 273, completed_chunks: 64, started_at: new Date().toISOString() },
    }] }) })
    await flushPromises()
    expect(wrapper.text()).toContain("已处理 64 / 273")
    expect(wrapper.text()).toContain("进度实时更新中")
    await vi.advanceTimersByTimeAsync(2400)
    expect(wrapper.text()).toContain("已用 2 秒")
    expect(wrapper.text()).toContain("40%")
    wrapper.unmount()
    expect(options.signal.aborted).toBe(true)
  })

  it("polls queued documents and stops after unmount", async () => {
    vi.useFakeTimers()
    vi.mocked(api.knowledgeDocuments).mockResolvedValue({ ...page, items: [{
      id: "doc-1", collection_id: "kb-1", filename: "a.md", sha256: "hash", mime_type: "text/markdown",
      size_bytes: 1, status: "PENDING", uploaded_by: "admin", uploader: { id: "admin", username: "admin" },
      index_version: 1, error_code: null, chunk_count: 0, index_settings: configuration.default_index_settings,
      index_stage: "QUEUED", index_progress: 0, index_stats: {}, embedding_profile: null, requires_reindex: false, created_at: "", updated_at: "",
    }] })
    const wrapper = mount(KnowledgeView, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    const initial = vi.mocked(api.knowledgeDocuments).mock.calls.length
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(vi.mocked(api.knowledgeDocuments).mock.calls.length).toBeGreaterThan(initial)
    wrapper.unmount()
    const stopped = vi.mocked(api.knowledgeDocuments).mock.calls.length
    await vi.advanceTimersByTimeAsync(10000)
    expect(vi.mocked(api.knowledgeDocuments).mock.calls.length).toBe(stopped)
  })
})
