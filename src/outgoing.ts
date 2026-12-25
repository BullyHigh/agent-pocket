import { computed, reactive, ref, type Ref } from 'vue'
import { decodeReply } from './questionReplies'
import type { Insertion, Page, SendMode } from './api'

type Outgoing = Insertion & {
  thread: string
  turn?: string
  mode: SendMode
  sending: boolean
}

// Keep local bubbles separate from versioned history, pagination and search.
export function useOutgoing(id: Ref<string>) {
  const messages = ref<Outgoing[]>([])
  const waiting = computed(() => messages.value.filter((m) => m.thread === id.value))

  function add(message: Omit<Outgoing, 'sending'>) {
    const entry = reactive({ ...message, sending: true })
    messages.value.push(entry)
    return entry
  }

  function dismiss(thread: string, clientId: string) {
    messages.value = messages.value.filter((m) => m.thread !== thread || m.clientId !== clientId)
  }

  function clear(thread?: string) {
    messages.value = thread ? messages.value.filter((m) => m.thread !== thread) : []
  }

  function reconcile(page: Page, more: boolean) {
    const { id: thread, turn, latest, inserts, queue } = page.thread
    if (!more && turn && inserts) {
      for (const m of inserts) {
        if (!waiting.value.some((entry) => entry.clientId === m.clientId))
          messages.value.push({ ...m, text: decodeReply(m.text)?.text ?? m.text, thread, turn, mode: 'steer', sending: false })
      }
    }
    if (!waiting.value.length) return
    const recorded = page.items.filter((m) => m.role === 'user')
    messages.value = messages.value.filter((m) => {
      if (m.thread !== thread) return true
      if (recorded.some((item) => item.clientId === m.clientId)) return false
      // Older servers omit clientId for the initial user item of a turn.
      if (m.mode === 'start')
        return !m.turn || !recorded.some((item) => item.id.startsWith(m.turn + '/'))
      if (more) return true
      if (m.mode === 'queue')
        return !queue?.items.some((item) => (item.clientId ?? item.id) === m.clientId)
      return !latest || m.turn === latest
    })
  }

  return { waiting, add, dismiss, clear, reconcile }
}
