import { ref, watch } from 'vue'

/** Keep layout choices on this device, including when storage is unavailable. */
export function useLayoutPreference(key: string) {
  let initial = false
  try { initial = localStorage.getItem(key) === 'true' } catch { /* Use the default layout. */ }
  const collapsed = ref(initial)
  watch(collapsed, value => {
    try { localStorage.setItem(key, String(value)) } catch { /* The current view still works. */ }
  })
  return collapsed
}
