export const NOTIFICATIONS_CHANGED = 'notifications-changed'
export const NOTIFICATIONS_STORAGE_KEY = 'eah.notifications.changed'

export function notifyNotificationsChanged() {
  window.dispatchEvent(new Event(NOTIFICATIONS_CHANGED))
  try { localStorage.setItem(NOTIFICATIONS_STORAGE_KEY, crypto.randomUUID()) }
  catch { /* Other windows also refresh when focused or on the next poll. */ }
}
