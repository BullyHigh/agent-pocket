import { ref } from 'vue'
import { expect, test } from 'vitest'
import { useOutgoing } from './outgoing'
import type { Page } from './api'

const thread = { id: 'a', state: 'active', turn: 't', latest: 't', title: '测试', project: 'p', updated: 0 }
const item = { text: '相同内容', role: 'user' as const }

test('a new chat keeps its first bubble across navigation, old pages and a delayed receipt', () => {
  const id = ref('new')
  const out = useOutgoing(id)
  const entry = out.add({ thread: 'new', clientId: 'local', text: item.text, files: [], mode: 'start' })
  expect(out.waiting.value[0].sending).toBe(true)
  Object.assign(entry, { thread: 'a', turn: 't', sending: false })
  expect(out.waiting.value).toHaveLength(0)
  id.value = 'a'
  const page: Page = { thread, items: [{ ...item, id: 'old/1' }] }
  out.reconcile(page, false)
  expect(out.waiting.value[0].sending).toBe(false)
  out.reconcile({ thread, items: [{ ...item, id: 't/2' }] }, false)
  expect(out.waiting.value).toHaveLength(0)
})

test('history may arrive before the HTTP response, and the queue is independent of inserts', () => {
  const out = useOutgoing(ref('a'))
  const message = { thread: 'a', text: item.text, files: ['表格.xls'] }
  const first = out.add({ ...message, mode: 'start', clientId: 'first' })
  out.add({ ...message, mode: 'queue', clientId: 'queued', turn: 't' })
  out.add({ ...message, mode: 'steer', clientId: 'inserted', turn: 't' })
  out.reconcile({ thread, items: [{ ...item, id: 't/1', clientId: 'first' }] }, false)
  first.sending = false
  expect(out.waiting.value.map(m => m.clientId)).toEqual(['queued', 'inserted'])
  const queue = { count: 1, items: [{ ...message, id: 'x', clientId: 'queued', version: 'v' }] }
  out.reconcile({ thread: { ...thread, queue }, items: [] }, false)
  expect(out.waiting.value.map(m => m.clientId)).toEqual(['inserted'])
  out.clear()
  expect(out.waiting.value).toHaveLength(0)
})
