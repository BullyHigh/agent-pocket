import type { Message, Question } from './api'

const start = '<send_user_message_question_reply>'
const end = '</send_user_message_question_reply>'
const skip = '跳过这份表单，不作选择。'

function itemId(id: string) {
  return id.slice(id.indexOf('/') + 1)
}

export function answerText(lines: string[] | null) {
  if (!lines) return skip
  return lines.length === 1 ? lines[0] : lines.map((v, i) => `${i + 1}. ${v}`).join('\n')
}

// Use the same per-question keys that Codex puts in desktop transcripts.
export function encodeReply(id: string, questions: Question[], answers: string[] | null) {
  const entries = questions.map((q, i) => ({
    questionItemId: JSON.stringify(['request_user_input_async', itemId(id), i]),
    question: q.title,
    answer: answers ? answers[i] : skip,
  }))
  return start + '\n' + JSON.stringify(entries) + '\n' + end + '\n'
}

// Only unwrap a complete reply. Preserve quoted examples and damaged text.
export function decodeReply(value: string) {
  if (!value.trimStart().startsWith(start)) return
  const text = value.trim()
  if (!text.endsWith(end)) return
  try {
    const entries = JSON.parse(text.slice(start.length, -end.length))
    if (!Array.isArray(entries) || !entries.length) return
    const replies: QuestionReply[] = []
    for (const row of entries) {
      if (typeof row?.questionItemId !== 'string' || typeof row.question !== 'string' ||
          typeof row.answer !== 'string' || !row.answer.trim()) return
      const key = JSON.parse(row.questionItemId)
      if (!Array.isArray(key) || key.length !== 3 || key[0] !== 'request_user_input_async' ||
          typeof key[1] !== 'string' || !key[1] || !Number.isSafeInteger(key[2]) || key[2] < 0)
        return
      replies.push({ id: key[1], index: key[2], title: row.question, answer: row.answer })
    }
    const lines = replies.every((r) => r.answer === skip) ? null : replies.map((r) => r.answer)
    return { text: answerText(lines), replies }
  } catch {
    return
  }
}

export type QuestionReply = { id: string; index: number; title: string; answer: string }

export function displayReply(message: Message): Message {
  if (message.role !== 'user' || message.replies) return message
  const reply = decodeReply(message.text)
  return reply ? { ...message, ...reply } : message
}

export function answeredForms(items: Message[], inserts?: { text: string }[]) {
  const replies = new Map<string, Map<number, QuestionReply>>()
  function collect(rows?: QuestionReply[]) {
    for (const reply of rows ?? []) {
      if (!replies.has(reply.id)) replies.set(reply.id, new Map())
      replies.get(reply.id)!.set(reply.index, reply)
    }
  }
  for (const message of items) collect(message.replies)
  for (const insert of inserts ?? []) collect(decodeReply(insert.text)?.replies)
  const answered = new Map<string, 'answered' | 'skipped'>()
  if (!replies.size) return answered
  for (const m of items) {
    if (!m.questions?.length) continue
    const group = replies.get(itemId(m.id))
    if (!group || !m.questions.every((q, i) => group.get(i)?.title === q.title)) continue
    const skipped = m.questions.every((_, i) => group.get(i)?.answer === skip)
    answered.set(m.id, skipped ? 'skipped' : 'answered')
  }
  return answered
}
