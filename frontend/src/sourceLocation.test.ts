import { describe, expect, it } from "vitest"
import { locateTextChunk } from "./sourceLocation"
import type { KnowledgeChunk } from "./api/types"

const chunk = (id: string, chunk_index: number, content: string): KnowledgeChunk => ({ id, chunk_index, content, page_number: 1 })
describe("original text location", () => {
  it("maps parser-normalized whitespace and controls back to exact original characters", () => {
    const text = "\uFEFF# 制度\r\n\r\n预算  上限\u0000：一万元。\r\n\r\n申请人不得自审。"
    const chunks = [chunk("a", 0, "# 制度\n\n预算 上限：一万元。"), chunk("b", 1, "申请人不得自审。")]
    const first = locateTextChunk(text, chunks, "a")!
    expect(text.slice(first.start, first.end)).toBe("# 制度\r\n\r\n预算  上限\u0000：一万元。")
    const last = locateTextChunk(text, chunks, "b")!
    expect(text.slice(last.start, last.end)).toBe("申请人不得自审。")
  })
  it("respects overlapping chunks and the correct repeated occurrence", () => {
    const text = "开头相同文字，中间相同文字，结尾。"
    const chunks = [chunk("a", 0, "开头相同文字，中间"), chunk("b", 1, "中间相同文字，结尾。")]
    expect(locateTextChunk(text, chunks, "b")?.start).toBe(7)
  })
  it("does not guess when the index no longer matches the original", () => {
    expect(locateTextChunk("新的制度正文", [chunk("a", 0, "旧的制度正文")], "a")).toBeNull()
    expect(locateTextChunk("相同文字", [chunk("a", 0, "不存在的前文"), chunk("b", 1, "相同文字")], "b")).toBeNull()
  })
})
