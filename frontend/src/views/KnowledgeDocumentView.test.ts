import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { ref } from "vue"

import { api, ApiError } from "../api/client"
import KnowledgeDocumentView from "./KnowledgeDocumentView.vue"

const route = { params: { documentId: "doc-1" }, query: {} as Record<string, string> }
vi.mock("vue-router", () => ({ useRoute: () => route }))
vi.mock("../auth/store", () => ({ auth: { user: ref({ roles: ["ADMIN"] }) } }))
vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error {
    constructor(message: string, public readonly status: number) { super(message) }
  },
  api: {
    knowledgeDocument: vi.fn(), knowledgeEvents: vi.fn(), reindexKnowledgeDocument: vi.fn(),
    knowledgeOcrEvidence: vi.fn(),
  },
}))

const document = {
  id: "doc-1", collection_id: "kb-1", filename: "采购.pdf", sha256: "hash", mime_type: "application/pdf",
  size_bytes: 100, status: "INDEXING" as const, uploaded_by: "admin", uploader: { id: "admin", username: "admin" },
  index_version: 1, error_code: null, chunk_count: 0, chunks: [],
  index_settings: { split_mode: "recursive" as const, chunk_size: 700, chunk_overlap: 100, semantic_threshold: 0.65 },
  index_stage: "EMBEDDING", index_progress: 30, index_stats: {}, embedding_profile: null,
  requires_reindex: false, created_at: "", updated_at: "2026-11-20T10:00:00Z",
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  route.query = {}
  vi.mocked(api.knowledgeDocument).mockResolvedValue(document)
  vi.mocked(api.knowledgeEvents).mockRejectedValue(new Error("offline"))
})
afterEach(() => vi.useRealTimers())

it("shows image evidence and the conflicting OCR values requiring manual confirmation", async () => {
  const release = vi.fn()
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL() { return "blob:source-crop" }
    static revokeObjectURL = release
  })
  vi.mocked(api.knowledgeDocument).mockResolvedValue({
    ...document,
    status: "READY",
    index_stats: {
      ocr_pages: [2, 3], physical_pages: 3,
      ocr_trace: [
        { page: 2, strategy: "TESSERACT_PSM_3", result: "SUSPECT_FIELD" },
        {
          page: 2, strategy: "OLLAMA_FIELD_REVIEW", result: "FIELD_CONFLICT",
          field: "可供数量", original_value: "308", candidate_value: "30台",
          model: "qwen3-vl:2b", model_value: "30台", crop: { scale: 2400, bounds: [1, 2, 3, 4] },
        },
      ],
    },
  })
  vi.mocked(api.knowledgeOcrEvidence).mockResolvedValue(new Blob([], { type: "image/png" }))
  const wrapper = mount(KnowledgeDocumentView, { global: { stubs: {
    RouterLink: true, OriginalDocument: true,
  } } })
  try {
    await flushPromises()
    const review = wrapper.get('[aria-label="PDF 识别与校准"]')
    expect(review.text()).toContain("第 2 页有报价字段需要人工确认")
    expect(review.text()).toContain("初次 OCR「308」")
    expect(review.text()).toContain("qwen3-vl:2b「30台」")
    const imageButton = review.findAll("button").find(button => button.text() === "查看原图局部")!
    await imageButton.trigger("click")
    await flushPromises()
    expect(api.knowledgeOcrEvidence).toHaveBeenCalledWith("doc-1", 1, 1, expect.any(AbortSignal))
    expect(review.get('img[alt="第 2 页原图局部 · 可供数量"]').attributes("src")).toBe("blob:source-crop")
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
  expect(release).toHaveBeenCalledWith("blob:source-crop")
})

it("filters the stream to this document and loads final chunks when indexing completes", async () => {
  let options!: Parameters<typeof api.knowledgeEvents>[1]
  vi.mocked(api.knowledgeEvents).mockImplementation((_id, value) => {
    options = value
    options.onOpen?.()
    return new Promise(resolve => { options.signal.addEventListener("abort", () => resolve(), { once: true }) })
  })
  const wrapper = mount(KnowledgeDocumentView, { global: { stubs: { RouterLink: true, OriginalDocument: true } } })
  await flushPromises()
  expect(api.knowledgeEvents).toHaveBeenCalledWith("kb-1", expect.objectContaining({ documentId: "doc-1" }))
  options.onEvent({ id: "1", event: "progress", data: JSON.stringify({ collection_id: "kb-1", documents: [{
    ...document, index_progress: 40, index_stats: { completed_chunks: 64, total_chunks: 273 },
  }] }) })
  await flushPromises()
  expect(wrapper.text()).toContain("已处理 64 / 273")
  vi.mocked(api.knowledgeDocument).mockResolvedValue({ ...document, status: "READY", index_stage: "READY", index_progress: 100, chunk_count: 273 })
  options.onEvent({ id: "2", event: "progress", data: JSON.stringify({ collection_id: "kb-1", documents: [{
    ...document, status: "READY", index_stage: "READY", index_progress: 100,
  }] }) })
  await flushPromises()
  expect(api.knowledgeDocument).toHaveBeenCalledTimes(2)
  expect(wrapper.get('.document-status').text()).toContain("可检索")
  expect(options.signal.aborted).toBe(true)
  wrapper.unmount()
})

it("stops retrying and hides the document when fallback refresh loses permission", async () => {
  const wrapper = mount(KnowledgeDocumentView, { global: { stubs: { RouterLink: true, OriginalDocument: true } } })
  await flushPromises()
  vi.mocked(api.knowledgeDocument).mockRejectedValue(new ApiError("无权限", 403, "FORBIDDEN"))
  await vi.advanceTimersByTimeAsync(1500)
  await flushPromises()
  const count = vi.mocked(api.knowledgeDocument).mock.calls.length
  expect(wrapper.text()).toContain("无权限")
  expect(wrapper.text()).not.toContain("采购.pdf")
  await vi.advanceTimersByTimeAsync(15000)
  expect(vi.mocked(api.knowledgeDocument).mock.calls.length).toBe(count)
  wrapper.unmount()
})

it("passes a citation location to the source viewer and highlights only the selected indexed chunk", async () => {
  route.query = { chunk: "target", page: "140" }
  vi.mocked(api.knowledgeDocument).mockResolvedValue({ ...document, status: "READY", chunks: [
    { id: "first", chunk_index: 0, content: "第一页内容", page_number: 1 },
    { id: "target", chunk_index: 1, content: "第140页命中段落", page_number: 140 },
  ] })
  const wrapper = mount(KnowledgeDocumentView, { global: { stubs: { RouterLink: true, OriginalDocument: true } } })
  await flushPromises()
  expect(wrapper.findComponent({ name: "OriginalDocument" }).props()).toMatchObject({ chunkId: "target", page: "140" })
  expect(wrapper.findAll(".referenced-chunk")).toHaveLength(1)
  expect(wrapper.get(".referenced-chunk mark").text()).toBe("第140页命中段落")
  wrapper.unmount()
})

it("passes the requested supplier to the dossier panel from a knowledge-document link", async () => {
  route.query = { supplier: "DEMO008", supplierChunk: "company-source" }
  vi.mocked(api.knowledgeDocument).mockResolvedValue({ ...document, status: "READY" })
  const wrapper = mount(KnowledgeDocumentView, { global: { stubs: {
    RouterLink: true, OriginalDocument: true, SupplierExtractionPanel: true,
  } } })
  await flushPromises()
  expect(wrapper.get('a[href="#supplier-dossier-status"]').text()).toBe("查看供应商档案状态")
  expect(wrapper.getComponent({ name: "SupplierExtractionPanel" }).props()).toMatchObject({
    supplier: "DEMO008", supplierChunk: "company-source",
  })
  expect(wrapper.getComponent({ name: "OriginalDocument" }).props("chunkId")).toBeUndefined()
  expect(wrapper.get("supplier-extraction-panel-stub").element.nextElementSibling?.tagName).toBe("ORIGINAL-DOCUMENT-STUB")
  wrapper.unmount()
})
