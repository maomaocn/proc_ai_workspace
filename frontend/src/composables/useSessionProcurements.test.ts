import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { defineComponent, ref } from "vue"

import { api, ApiError } from "../api/client"
import type { ChatProcurement } from "../api/types"
import { useSessionProcurements } from "./useSessionProcurements"

vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error {
    constructor(message: string, public readonly status: number) { super(message) }
  },
  api: { sessionProcurements: vi.fn() },
}))

const row: ChatProcurement = { id: "p1", status: "DRAFT", version: 0, updated_at: "" }
beforeEach(() => {
  vi.useFakeTimers()
  vi.resetAllMocks()
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" })
  vi.mocked(api.sessionProcurements).mockResolvedValue([row])
})
afterEach(() => vi.useRealTimers())

function harness() {
  const id = ref("s1")
  let progress!: ReturnType<typeof useSessionProcurements>
  const wrapper = mount(defineComponent({
    setup() { progress = useSessionProcurements(id); return () => null },
  }))
  return { id, progress, wrapper }
}

it("refreshes business status independently of chat messages, and cleans up on unmount", async () => {
  const { progress, wrapper } = harness()
  await flushPromises()
  expect(progress.procurements.value.p1.status).toBe("DRAFT")
  vi.mocked(api.sessionProcurements).mockResolvedValue([{ ...row, status: "APPROVED", version: 3 }])
  await vi.advanceTimersByTimeAsync(5000)
  expect(progress.procurements.value.p1.status).toBe("APPROVED")
  const calls = vi.mocked(api.sessionProcurements).mock.calls
  const signal = calls[calls.length - 1][1]!
  wrapper.unmount()
  await vi.advanceTimersByTimeAsync(15000)
  expect(api.sessionProcurements).toHaveBeenCalledTimes(2)
  expect(signal.aborted).toBe(true)
})

it("ignores an older session response that arrives after a session switch", async () => {
  let resolve!: (value: ChatProcurement[]) => void
  vi.mocked(api.sessionProcurements).mockImplementationOnce(() => new Promise(done => { resolve = done }))
  const { id, progress, wrapper } = harness()
  id.value = "s2"
  await flushPromises()
  resolve([{ ...row, id: "private-old-session", status: "APPROVED" }])
  await flushPromises()
  expect(Object.keys(progress.procurements.value)).toEqual(["p1"])
  wrapper.unmount()
})

it("hides stale state and stops automatic retries after access is revoked", async () => {
  const { progress, wrapper } = harness()
  await flushPromises()
  vi.mocked(api.sessionProcurements).mockRejectedValue(new ApiError("forbidden", 403, "FORBIDDEN"))
  await vi.advanceTimersByTimeAsync(5000)
  expect(progress.state.value).toBe("error")
  expect(progress.procurements.value).toEqual({})
  await vi.advanceTimersByTimeAsync(15000)
  expect(api.sessionProcurements).toHaveBeenCalledTimes(2)
  wrapper.unmount()
})

it("pauses while hidden and refreshes after returning from another tab", async () => {
  const { progress, wrapper } = harness()
  await flushPromises()
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" })
  document.dispatchEvent(new Event("visibilitychange"))
  await vi.advanceTimersByTimeAsync(15000)
  expect(api.sessionProcurements).toHaveBeenCalledTimes(1)
  vi.mocked(api.sessionProcurements).mockResolvedValue([{ ...row, status: "PENDING_APPROVAL" }])
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" })
  document.dispatchEvent(new Event("visibilitychange"))
  await flushPromises()
  expect(progress.procurements.value.p1.status).toBe("PENDING_APPROVAL")
  wrapper.unmount()
})
