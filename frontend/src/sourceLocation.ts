import type { KnowledgeChunk } from "./api/types"

const ignored = /[\s\p{Cc}]+/gu
const compact = (value: string) => value.replace(ignored, "")

/** Resolve chunks in source order; repeated phrases and overlapping windows keep their position. */
export function locateTextChunk(
  text: string, chunks: KnowledgeChunk[], targetId: string, excerpt?: { start: number; end: number },
) {
  const normalized = compact(text)
  let cursor = 0
  for (const chunk of [...chunks].sort((a, b) => a.chunk_index - b.chunk_index)) {
    const needle = compact(chunk.content)
    if (!needle) continue
    let start = normalized.indexOf(needle, cursor)
    // Do not guess a later location after any preceding chunk fails to match the source.
    if (start < 0) return null
    if (chunk.id !== targetId) { cursor = start + 1; continue }
    let end = start + needle.length
    if (excerpt) {
      if (excerpt.start < 0 || excerpt.end > chunk.content.length || excerpt.start >= excerpt.end) return null
      end = start + compact(chunk.content.slice(0, excerpt.end)).length
      start += compact(chunk.content.slice(0, excerpt.start)).length
      if (start >= end) return null
    }
    let sourceStart = start, sourceEnd = end, removed = 0
    for (const whitespace of text.matchAll(ignored)) {
      const offset = whitespace.index - removed
      if (offset <= start) sourceStart += whitespace[0].length
      if (offset < end) sourceEnd += whitespace[0].length
      removed += whitespace[0].length
      if (offset >= end) break
    }
    return { start: sourceStart, end: sourceEnd }
  }
  return null
}
