import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { api, ApiError } from "../api/client"
import DocumentGuide from "./DocumentGuide.vue"
import type { KnowledgeDocumentGuide } from "../api/types"

vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error {},
  api: { knowledgeDocumentGuide: vi.fn() },
}))
const data: KnowledgeDocumentGuide = {
  document_id: "doc-1", filename: "采购规则.md", index_version: 1, mode: "HEADINGS",
  overview: "耗材采购前核对规格、库存、预算。", source: "INDEXED_TEXT", total_entries: 1, truncated: false,
  entries: [{ title: "耗材采购规则", level: 1, page_number: 3, chunk_id: "chunk-1", chunk_index: 0, excerpt: "实际规则正文" }],
}

describe("document content guide", () => {
  it("shows cited headings and emits a topic without automatically searching", async () => {
    vi.mocked(api.knowledgeDocumentGuide).mockResolvedValue(data)
    const wrapper = mount(DocumentGuide, { props: { documentId: "doc-1" }, global: { stubs: { RouterLink: true } } })
    await flushPromises()
    expect(api.knowledgeDocumentGuide).toHaveBeenLastCalledWith("doc-1")
    expect(wrapper.text()).toContain("内容预览 · 原文摘录")
    expect(wrapper.text()).toContain("第 3 页")
    await wrapper.get(".document-guide-entries button").trigger("click")
    expect(wrapper.emitted("topic")).toEqual([["耗材采购规则"]])
    wrapper.unmount()
  })

  it("labels excerpt fallback and does not misrepresent it as a full directory", async () => {
    vi.mocked(api.knowledgeDocumentGuide).mockResolvedValue({ ...data, mode: "EXCERPTS" })
    const wrapper = mount(DocumentGuide, { props: { documentId: "doc-1" }, global: { stubs: { RouterLink: true } } })
    await flushPromises()
    expect(wrapper.text()).toContain("正文主题摘录")
    expect(wrapper.text()).toContain("未识别到明确标题")
    wrapper.unmount()
  })

  it("shows permission errors without content and can retry", async () => {
    vi.mocked(api.knowledgeDocumentGuide).mockRejectedValueOnce(new ApiError("无读取权限", 403, "FORBIDDEN"))
    const wrapper = mount(DocumentGuide, { props: { documentId: "doc-1" }, global: { stubs: { RouterLink: true } } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain("无读取权限")
    expect(wrapper.find(".document-guide-entries").exists()).toBe(false)
    vi.mocked(api.knowledgeDocumentGuide).mockResolvedValue(data)
    await wrapper.get("button").trigger("click")
    await flushPromises()
    expect(wrapper.text()).toContain("耗材采购规则")
    wrapper.unmount()
  })
})
