import { describe, expect, it } from "vitest"
import { readSse } from "./sse"
import type { SseEvent } from "./sse"

describe("SSE reader", () => {
  it("handles split UTF-8, CRLF boundaries, multiline data, comments and final frames", async () => {
    const input = ': keep-alive\r\nid: 7\r\nevent: progress\r\ndata: 第一行\r\ndata: 第二行\r\n\r\nid: 8\nevent: progress\ndata: 完成\n\n'
    const bytes = new TextEncoder().encode(input)
    const body = new ReadableStream<Uint8Array>({ start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]))
      controller.close()
    } })
    const events: SseEvent[] = []
    await readSse(body, event => events.push(event))
    expect(events).toEqual([
      { id: "7", event: "progress", data: "第一行\n第二行" },
      { id: "8", event: "progress", data: "完成" },
    ])
  })

  it("delivers the first event before the response closes", async () => {
    let controller!: ReadableStreamDefaultController<Uint8Array>
    const body = new ReadableStream<Uint8Array>({ start(value) { controller = value } })
    const events: SseEvent[] = []
    let delivered!: () => void
    const first = new Promise<void>(resolve => { delivered = resolve })
    const pending = readSse(body, event => { events.push(event); delivered() })
    controller.enqueue(new TextEncoder().encode('event: progress\ndata: working\n\n'))
    await first
    expect(events[0]?.data).toBe("working")
    controller.enqueue(new TextEncoder().encode('data: ready\n\n'))
    controller.close()
    await pending
    expect(events).toHaveLength(2)
  })

  it("discards incomplete events at EOF so reconnect can resync", async () => {
    const body = new ReadableStream<Uint8Array>({ start(controller) {
      controller.enqueue(new TextEncoder().encode('data: incomplete'))
      controller.close()
    } })
    const events: SseEvent[] = []
    await readSse(body, event => events.push(event))
    expect(events).toEqual([])
  })
})
