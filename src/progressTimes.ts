import type { Message } from './api'

// The feed is in conversation order, including any earlier pages loaded so far.
export function progressTimes(messages: readonly Message[], finalReplies?: ReadonlySet<string>) {
  const marked = new Set<string>()
  let lastFinal = -Infinity
  let lastSlot: number | undefined
  for (const m of messages) {
    const at = m.completedAtMs
    if (!at || m.role !== 'assistant' || m.questions || !m.text.trim()) continue
    if (m.phase === 'final_answer' || finalReplies?.has(m.id)) {
      lastFinal = at
      continue
    }
    if (m.phase !== 'commentary' && m.phase !== 'partial_answer') continue

    // Use the device's :00 and :30, even in zones offset by 45 minutes.
    const slot = Math.floor(at / 60_000) - (new Date(at).getMinutes() % 30)
    if (slot === lastSlot) continue
    lastSlot = slot
    // A recent answer skips this slot, without deferring the label to a later message.
    if (at - lastFinal >= 10 * 60_000) marked.add(m.id)
  }
  return marked
}
