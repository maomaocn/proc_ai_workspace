import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { defineComponent, ref } from "vue"
import { api, ApiError } from "../api/client"
import type { ProcurementAnalysis } from "../api/types"
import { readyAnalysis } from "../analysisFixtures"
import { useAnalysisProgress } from "./useAnalysisProgress"

vi.mock("../api/client", () => ({
  ApiError: class ApiError extends Error { constructor(message: string, public readonly status: number) { super(message) } },
  api: { analysisEvents: vi.fn(), latestAnalysis: vi.fn() },
}))

beforeEach(() => { vi.useFakeTimers(); vi.resetAllMocks() })
afterEach(() => vi.useRealTimers())
function harness() {
  const analysis = ref<ProcurementAnalysis | null>({ ...readyAnalysis, status: "PENDING", current_agent: "QUEUED", outputs: {}, report: null, updated_at: readyAnalysis.created_at })
  const complete = vi.fn()
  let progress!: ReturnType<typeof useAnalysisProgress>
  const wrapper = mount(defineComponent({ setup() {
    progress = useAnalysisProgress(ref("request-1"), analysis, complete)
    return () => null
  } }))
  return { analysis, complete, progress, wrapper }
}

it("updates stages before stream close, suppresses polling and releases the connection at completion", async () => {
  let options!: Parameters<typeof api.analysisEvents>[1]
  vi.mocked(api.analysisEvents).mockImplementation((_id, value) => {
    options = value; options.onOpen?.()
    return new Promise(resolve => { options.signal.addEventListener("abort", () => resolve(), { once: true }) })
  })
  const { analysis, complete, wrapper } = harness()
  await vi.advanceTimersByTimeAsync(2100)
  expect(api.latestAnalysis).not.toHaveBeenCalled()
  options.onEvent({ id: "1", event: "analysis", data: JSON.stringify(readyAnalysis) })
  await flushPromises()
  expect(analysis.value?.status).toBe("READY")
  expect(complete).toHaveBeenCalledTimes(1)
  expect(options.signal.aborted).toBe(true)
  wrapper.unmount()
})

it("falls back to reads after connection failures and stops when the report becomes ready", async () => {
  vi.mocked(api.analysisEvents).mockRejectedValue(new Error("offline"))
  vi.mocked(api.latestAnalysis).mockResolvedValue(readyAnalysis)
  const { analysis, complete, wrapper } = harness()
  await flushPromises()
  await vi.advanceTimersByTimeAsync(2100)
  expect(analysis.value?.status).toBe("READY")
  expect(complete).toHaveBeenCalledOnce()
  const reads = vi.mocked(api.latestAnalysis).mock.calls.length
  await vi.advanceTimersByTimeAsync(10000)
  expect(api.latestAnalysis).toHaveBeenCalledTimes(reads)
  wrapper.unmount()
})

it("clears report data and stops retries when stream authorization is revoked", async () => {
  vi.mocked(api.analysisEvents).mockRejectedValue(new ApiError("forbidden", 403, "FORBIDDEN"))
  const { analysis, progress, wrapper } = harness()
  await flushPromises()
  expect(analysis.value).toBeNull()
  expect(progress.error.value).toContain("权限已失效")
  await vi.advanceTimersByTimeAsync(10000)
  expect(api.latestAnalysis).not.toHaveBeenCalled()
  expect(api.analysisEvents).toHaveBeenCalledOnce()
  wrapper.unmount()
})
