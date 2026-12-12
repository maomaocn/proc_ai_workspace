import { onUnmounted, ref } from "vue"
import { api, ApiError } from "../api/client"
import type { KnowledgeProgressSnapshot } from "../api/types"

export function useKnowledgeProgress(onSnapshot: (snapshot: KnowledgeProgressSnapshot) => void) {
  const state = ref<"idle" | "connecting" | "live" | "retrying" | "denied">("idle")
  let key = ""
  let generation = 0
  let controller: AbortController | undefined
  let retryTimer: ReturnType<typeof setTimeout> | undefined
  let watchdog: ReturnType<typeof setTimeout> | undefined
  let attempts = 0

  function stop() {
    key = ""
    generation++
    clearTimeout(retryTimer)
    clearTimeout(watchdog)
    controller?.abort()
    controller = undefined
    state.value = "idle"
  }

  function start(collectionId: string, documentId?: string) {
    const next = `${collectionId}:${documentId || ""}`
    if (key === next) return
    stop()
    key = next
    attempts = 0
    const current = generation
    async function connect() {
      if (current !== generation || !key) return
      state.value = attempts ? "retrying" : "connecting"
      const connection = new AbortController()
      controller = connection
      const activity = () => {
        if (current !== generation || !key) return
        clearTimeout(watchdog)
        watchdog = setTimeout(() => connection.abort(), 25000)
      }
      activity()
      try {
        await api.knowledgeEvents(collectionId, {
          signal: connection.signal, documentId,
          onOpen: () => { if (current === generation) { state.value = "live"; attempts = 0; activity() } },
          onActivity: activity,
          onEvent: event => {
            if (current !== generation) return
            if (event.event === "access_denied") throw new ApiError("知识库访问权限已失效", 403, "FORBIDDEN")
            if (event.event !== "progress") return
            const snapshot = JSON.parse(event.data) as KnowledgeProgressSnapshot
            if (snapshot.collection_id !== collectionId || !Array.isArray(snapshot.documents)) {
              throw new Error("Invalid progress snapshot")
            }
            onSnapshot(snapshot)
          },
        })
      } catch (error) {
        if (current !== generation || !key) return
        if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
          state.value = "denied"
          key = ""
          return
        }
      } finally {
        if (current === generation) clearTimeout(watchdog)
      }
      if (current !== generation || !key) return
      state.value = "retrying"
      attempts++
      retryTimer = setTimeout(() => { void connect() }, Math.min(1000 * 2 ** attempts, 10000))
    }
    void connect()
  }

  onUnmounted(stop)
  return { state, start, stop }
}
