import { onMounted, onUnmounted, ref, watch, type Ref } from "vue"

import { api, ApiError } from "../api/client"
import type { ChatProcurement } from "../api/types"

export function useSessionProcurements(sessionId: Readonly<Ref<string>>) {
  const procurements = ref<Record<string, ChatProcurement>>({})
  const state = ref<"loading" | "ready" | "error">("loading")
  let timer: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | undefined
  let generation = 0
  let disposed = false

  function cancel() {
    generation++
    clearTimeout(timer)
    controller?.abort()
  }

  async function refresh() {
    cancel()
    const current = generation
    const id = sessionId.value
    if (disposed || !id || document.visibilityState === "hidden") return
    controller = new AbortController()
    let retry = true
    try {
      const rows = await api.sessionProcurements(id, controller.signal)
      if (disposed || current !== generation || id !== sessionId.value) return
      procurements.value = Object.fromEntries(rows.map(row => [row.id, row]))
      state.value = "ready"
      retry = rows.some(row => !["CLOSED", "REJECTED", "CANCELLED"].includes(row.status))
    } catch (error) {
      if (disposed || current !== generation || id !== sessionId.value) return
      // Do not keep presenting a cached draft/approval as the current business state after a read
      // fails. The link remains available, and focus or the next read can restore it safely.
      procurements.value = {}
      state.value = "error"
      retry = !(error instanceof ApiError && [401, 403, 404].includes(error.status))
    }
    if (!disposed && current === generation && retry) {
      timer = setTimeout(() => { void refresh() }, 5000)
    }
  }

  function onVisibility() {
    if (document.visibilityState === "hidden") cancel()
    else void refresh()
  }
  function onFocus() { void refresh() }
  watch(sessionId, () => {
    cancel()
    procurements.value = {}
    state.value = "loading"
    void refresh()
  }, { immediate: true })
  onMounted(() => {
    window.addEventListener("focus", onFocus)
    document.addEventListener("visibilitychange", onVisibility)
  })
  onUnmounted(() => {
    disposed = true
    cancel()
    window.removeEventListener("focus", onFocus)
    document.removeEventListener("visibilitychange", onVisibility)
  })
  return { procurements, state, refresh }
}
