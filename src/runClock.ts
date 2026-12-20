import { computed, onBeforeUnmount, ref, watch } from 'vue'

// Allow two normal polling intervals. Only a successful latest-page read
// extends the deadline, including when the server returns 204.
const graceMs = 6000

export function useRunClock(syncedAt: () => number) {
  const now = ref(0)
  const delayed = computed(() => !!syncedAt() && now.value >= syncedAt() + graceMs)
  let timer = 0
  function tick() {
    clearTimeout(timer)
    const last = syncedAt()
    if (!last || document.hidden) return
    const deadline = last + graceMs
    now.value = Math.min(Date.now(), deadline)
    if (now.value < deadline) {
      timer = window.setTimeout(tick, Math.min(1000 - (now.value % 1000), deadline - now.value))
    }
  }
  watch(syncedAt, tick, { immediate: true })
  document.addEventListener('visibilitychange', tick)
  onBeforeUnmount(() => {
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', tick)
  })
  return { now, delayed }
}
