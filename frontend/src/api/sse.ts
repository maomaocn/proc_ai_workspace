export interface SseEvent {
  id: string
  event: string
  data: string
}

// Network chunks do not align with UTF-8 characters, lines, or SSE events.
export async function readSse(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: SseEvent) => void,
  onActivity?: () => void,
): Promise<void> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ""
  let id = ""
  let event = "message"
  let data: string[] = []
  const line = (value: string) => {
    if (value === "") {
      if (data.length) onEvent({ id, event, data: data.join("\n") })
      event = "message"
      data = []
      return
    }
    if (value.startsWith(":")) return
    const separator = value.indexOf(":")
    const field = separator < 0 ? value : value.slice(0, separator)
    let content = separator < 0 ? "" : value.slice(separator + 1)
    if (content.startsWith(" ")) content = content.slice(1)
    if (field === "data") data.push(content)
    if (field === "event") event = content
    if (field === "id" && !content.includes("\0")) id = content
  }
  const drain = (eof = false) => {
    let end: number
    while ((end = buffer.search(/[\r\n]/)) >= 0) {
      if (!eof && buffer[end] === "\r" && end === buffer.length - 1) break
      const value = buffer.slice(0, end)
      const length = buffer[end] === "\r" && buffer[end + 1] === "\n" ? 2 : 1
      buffer = buffer.slice(end + length)
      line(value)
    }
    if (buffer.length + data.join("\n").length > 2 * 1024 * 1024) throw new Error("SSE event too large")
  }
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      onActivity?.()
      buffer += decoder.decode(value, { stream: true })
      drain()
    }
    buffer += decoder.decode()
    drain(true)
    // An incomplete event at EOF is deliberately discarded; reconnect fetches current state.
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
