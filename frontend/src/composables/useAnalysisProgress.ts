import { onUnmounted, ref, watch, type Ref } from "vue"

import { api, ApiError } from "../api/client"
import type { ProcurementAnalysis } from "../api/types"

export function useAnalysisProgress(requestId: Readonly<Ref<string>>, analysis: Ref<ProcurementAnalysis | null>, onComplete: () => void) {
  const transport = ref("connecting")
  const error = ref("")
  let generation = 0
  let currentKey = ""
  let controller: AbortController | undefined
  let retry: ReturnType<typeof setTimeout> | undefined
  let poll: ReturnType<typeof setTimeout> | undefined
  let watchdog: ReturnType<typeof setTimeout> | undefined

  function stop() {
    generation++
    currentKey = ""
    controller?.abort()
    clearTimeout(retry); clearTimeout(poll); clearTimeout(watchdog)
  }
  function apply(value: ProcurementAnalysis | null) {
    if (!value || value.request_id !== requestId.value || value.id !== analysis.value?.id) return
    if (['READY', 'FAILED'].includes(analysis.value.status) && ['PENDING', 'RUNNING'].includes(value.status)) return
    if (Date.parse(value.updated_at) < Date.parse(analysis.value.updated_at)) return
    const wasActive = ["PENDING", "RUNNING"].includes(analysis.value.status)
    analysis.value = value
    if (wasActive && ["READY", "FAILED"].includes(value.status)) onComplete()
  }
  watch(() => `${requestId.value}:${analysis.value?.id}:${analysis.value?.status}`, () => {
    if (!analysis.value || !["PENDING", "RUNNING"].includes(analysis.value.status)) { stop(); return }
    const key = `${requestId.value}:${analysis.value.id}`
    if (key === currentKey) return
    stop()
    currentKey = key
    const epoch = generation
    const id = requestId.value
    error.value = ""
    const denied = (caught: unknown) => caught instanceof ApiError && [401, 403, 404].includes(caught.status)
    function failAccess() {
      stop()
      analysis.value = null
      error.value = "分析报告访问权限已失效，请重新登录或刷新页面。"
    }
    async function fallback() {
      if (epoch !== generation) return
      if (transport.value !== "live") {
        try { const value = await api.latestAnalysis(id); if (epoch === generation) apply(value) }
        catch (caught) { if (epoch === generation && denied(caught)) { failAccess(); return } }
      }
      if (epoch === generation) poll = setTimeout(() => { void fallback() }, 2000)
    }
    async function connect() {
      if (epoch !== generation) return
      transport.value = "connecting"
      controller = new AbortController()
      const connection = controller
      const activity = () => {
        if (epoch !== generation) return
        clearTimeout(watchdog)
        watchdog = setTimeout(() => connection.abort(), 25000)
      }
      activity()
      try {
        await api.analysisEvents(id, {
          signal: connection.signal, onActivity: activity,
          onOpen: () => { if (epoch === generation) transport.value = "live" },
          onEvent: event => {
            if (epoch !== generation) return
            if (event.event === "access_denied") throw new ApiError("权限失效", 403, "FORBIDDEN")
            if (event.event === "analysis") apply(JSON.parse(event.data) as ProcurementAnalysis | null)
          },
        })
      } catch (caught) {
        if (epoch === generation && denied(caught)) { failAccess(); return }
      }
      if (epoch !== generation) return
      clearTimeout(watchdog)
      transport.value = "retrying"
      retry = setTimeout(() => { void connect() }, 2000)
    }
    void connect()
    poll = setTimeout(() => { void fallback() }, 2000)
  }, { immediate: true })
  onUnmounted(stop)
  return { transport, error }
}
