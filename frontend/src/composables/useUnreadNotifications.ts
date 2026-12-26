import { onMounted, onUnmounted, readonly, ref, watch } from 'vue'
import { api } from '../api/client'
import { NOTIFICATIONS_CHANGED, NOTIFICATIONS_STORAGE_KEY } from '../notifications'

/** Own-account total, independent of the inbox's current page or filters. */
export function useUnreadNotifications(userId: () => string | undefined) {
  const unreadCount = ref(0)
  let revision = 0
  let controller: AbortController | undefined
  let timer: ReturnType<typeof setInterval> | undefined
  let disposed = false

  async function refresh() {
    const account = userId()
    const current = ++revision
    controller?.abort()
    if (!account || disposed) return
    controller = new AbortController()
    try {
      const total = await api.notificationUnreadCount(controller.signal)
      if (!disposed && current === revision && userId() === account) unreadCount.value = total
    } catch { /* Preserve the last known total during a temporary network failure. */ }
  }
  function refreshVisible() {
    if (document.visibilityState !== 'hidden') void refresh()
  }
  function storageChanged(event: StorageEvent) {
    if (event.key === NOTIFICATIONS_STORAGE_KEY) refreshVisible()
  }
  watch(userId, () => { unreadCount.value = 0; void refresh() }, { immediate: true })
  onMounted(() => {
    window.addEventListener(NOTIFICATIONS_CHANGED, refreshVisible)
    window.addEventListener('focus', refreshVisible)
    window.addEventListener('storage', storageChanged)
    document.addEventListener('visibilitychange', refreshVisible)
    timer = setInterval(refreshVisible, 30_000)
  })
  onUnmounted(() => {
    disposed = true
    revision++
    controller?.abort()
    clearInterval(timer)
    window.removeEventListener(NOTIFICATIONS_CHANGED, refreshVisible)
    window.removeEventListener('focus', refreshVisible)
    window.removeEventListener('storage', storageChanged)
    document.removeEventListener('visibilitychange', refreshVisible)
  })
  return { unreadCount: readonly(unreadCount) }
}
