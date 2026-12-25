import { expect, test } from 'vitest'
import { answeredForms, displayReply, encodeReply } from './questionReplies'
import type { Message } from './api'

function reply(answers: string[]): Message {
  const entries = answers.map((answer, i) => ({
    questionItemId: JSON.stringify(['request_user_input_async', 'call_1', i]),
    question: '问题' + i,
    answer,
  }))
  return {
    id: 'turn/r', role: 'user', clientId: 'local',
    text: '<send_user_message_question_reply>\n' + JSON.stringify(entries) +
      '\n</send_user_message_question_reply>\n',
  }
}

test('shows a native answer and marks only its matching form after pagination', () => {
  const result = displayReply(reply(['不包含小程序']))
  expect(result.text).toBe('不包含小程序')
  expect(result.clientId).toBe('local')
  const form: Message = {
    id: 'turn/call_1', role: 'assistant', text: '', questions: [{ title: '问题0', options: [] }],
  }
  expect(answeredForms([form, { ...form, id: 'turn/call_2' }, result])).toEqual(new Map([[form.id, 'answered']]))
  expect(answeredForms([{ ...form, questions: [...form.questions!, { title: '问题1', options: [] }] }, result]).size).toBe(0)
  expect(displayReply(reply(['一', '二'])).text).toBe('1. 一\n2. 二')
})

test('matches the desktop wire format and restores acknowledged skips before history catches up', () => {
  const questions = [{ title: '问题0', options: ['选项'] }, { title: '问题1', options: [] }]
  const form: Message = { id: 'turn/call_1', role: 'assistant', text: '', questions }
  const answers = ['选项', '补充\n第二行']
  expect(encodeReply(form.id, questions, answers)).toBe(reply(answers).text)
  const skipped = encodeReply(form.id, questions, null)
  expect(skipped).not.toContain('选项')
  expect(answeredForms([form], [{ text: skipped }]).get(form.id)).toBe('skipped')
})

test('preserves pasted examples, damaged envelopes and assistant text', () => {
  const original = reply(['<b>原样显示</b>'])
  for (const text of ['例如 ' + original.text, original.text + '补充', original.text.replace('questionItemId', 'other'),
    original.text.replace('[{', '['), original.text.replace('request_user_input_async', 'other')])
    expect(displayReply({ ...original, text }).text).toBe(text)
  expect(displayReply({ ...original, role: 'assistant' }).text).toBe(original.text)
})
