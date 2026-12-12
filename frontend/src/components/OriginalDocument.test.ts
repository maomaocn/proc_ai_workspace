import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { api } from "../api/client"
import OriginalDocument from "./OriginalDocument.vue"
import type { KnowledgeDocumentDetail } from "../api/types"

vi.mock("../api/client", () => ({ ApiError: class ApiError extends Error {}, api: { knowledgeSourceFile: vi.fn() } }))
const pdf: KnowledgeDocumentDetail = {
  id: "doc-1", collection_id: "kb-1", filename: "资料.pdf", sha256: "hash", mime_type: "application/pdf",
  size_bytes: 100, status: "READY", uploaded_by: "employee", uploader: { id: "employee", username: "employee" },
  index_version: 1, error_code: null, chunk_count: 2, index_settings: { split_mode: "fixed", chunk_size: 700, chunk_overlap: 0, semantic_threshold: 0.65 },
  index_stage: "READY", index_progress: 100, index_stats: { physical_pages: 140 }, embedding_profile: "ollama:bge-m3",
  requires_reindex: false, created_at: "", updated_at: "",
  chunks: [{ id: "ch-1", chunk_index: 0, content: "第一页", page_number: 1 }, { id: "ch-140", chunk_index: 1, content: "第140页实际内容", page_number: 140 }],
}
beforeEach(() => {
  vi.clearAllMocks()
  const NativeURL = URL
  vi.stubGlobal("URL", class extends NativeURL {
    static createObjectURL = vi.fn(() => "blob:http://localhost/source-1")
    static revokeObjectURL = vi.fn()
  })
  vi.mocked(api.knowledgeSourceFile).mockResolvedValue(new Blob(["%PDF-1.7"], { type: "application/pdf" }))
})
afterEach(() => vi.unstubAllGlobals())

describe("original document preview", () => {
  it("uses the actual chunk page, updates PDF location within the same document, and revokes blobs", async () => {
    const wrapper = mount(OriginalDocument, { props: { document: pdf, chunkId: "ch-140", page: "4" } })
    await flushPromises()
    expect(wrapper.get("iframe").attributes("src")).toContain("#page=140&view=FitH")
    expect(wrapper.text()).toContain("已定位原始PDF第 140 页")
    expect(wrapper.get("blockquote").text()).toBe("第140页实际内容")
    await wrapper.setProps({ chunkId: "ch-1", page: "1" })
    expect(wrapper.get("iframe").attributes("src")).toContain("#page=1&")
    expect(api.knowledgeSourceFile).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:http://localhost/source-1")
  })
  it("reports stale references and invalid page numbers without opening a guessed page", async () => {
    const wrapper = mount(OriginalDocument, { props: { document: pdf, chunkId: "removed", page: "140" } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain("引用片段已失效")
    expect(wrapper.find("iframe").exists()).toBe(false)
    await wrapper.setProps({ chunkId: undefined, page: "999" })
    expect(wrapper.text()).toContain("引用页码无效")
    expect(wrapper.find("iframe").exists()).toBe(false)
    await wrapper.setProps({ document: { ...pdf, chunks: [{ ...pdf.chunks[0]!, page_number: null }] }, chunkId: "ch-1", page: undefined })
    expect(wrapper.text()).toContain("缺少原始页码")
    expect(wrapper.find("iframe").exists()).toBe(false)
    wrapper.unmount()
  })
  it("highlights the exact paragraph from the original Markdown, safely rendering HTML as text", async () => {
    const text = "# 采购制度\r\n核对预算。\r\n<script>alert(1)</script>申请人不得自审。"
    vi.mocked(api.knowledgeSourceFile).mockResolvedValue(new Blob([text], { type: "text/plain" }))
    const doc = { ...pdf, filename: "制度.md", mime_type: "text/markdown", chunks: [
      { id: "a", chunk_index: 0, content: "# 采购制度\n核对预算。", page_number: 1 },
      { id: "b", chunk_index: 1, content: "<script>alert(1)</script>申请人不得自审。", page_number: 1 },
    ] }
    const wrapper = mount(OriginalDocument, { props: { document: doc, chunkId: "b" } })
    await flushPromises()
    expect(wrapper.get("pre mark").text()).toBe("<script>alert(1)</script>申请人不得自审。")
    expect(wrapper.find("script").exists()).toBe(false)
    expect(wrapper.text()).toContain("原文第 3 行附近")
    wrapper.unmount()
  })
  it("aborts a pending download when the document is left", async () => {
    vi.mocked(api.knowledgeSourceFile).mockImplementation(() => new Promise(() => {}))
    const wrapper = mount(OriginalDocument, { props: { document: pdf, chunkId: "ch-1" } })
    const calls = vi.mocked(api.knowledgeSourceFile).mock.calls
    const signal = calls[calls.length - 1]![1]
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
  })
  it("highlights only the referenced supplier within an overlapping Markdown chunk", async () => {
    const prior = "## DEMO016\r\n交期：4个工作日。\r\n\r\n"
    const supplier = "## DEMO017\r\n交期：18个工作日。"
    vi.mocked(api.knowledgeSourceFile).mockResolvedValue(new Blob([prior + supplier], { type: "text/plain" }))
    const content = (prior + supplier).replace(/\r\n/g, "\n")
    const doc = { ...pdf, filename: "报价.md", mime_type: "text/markdown", chunks: [
      { id: "quotation", chunk_index: 0, content, page_number: 1 },
    ] }
    const wrapper = mount(OriginalDocument, {
      props: { document: doc, chunkId: "quotation", excerpt: { start: content.indexOf("## DEMO017"), end: content.length } },
    })
    await flushPromises()
    expect(wrapper.get("pre mark").text()).toContain("18个工作日")
    expect(wrapper.get("pre mark").text()).not.toContain("DEMO016")
    expect(wrapper.get("pre mark").text()).not.toContain("4个工作日")
    expect(wrapper.text()).toContain("原文第 4 行附近")
    wrapper.unmount()
  })
})
