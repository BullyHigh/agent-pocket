import { expect, test } from 'vitest'
import type { Message } from './api'
import { progressTimes } from './progressTimes'

function progress(id: string, hour: number, minute: number, day = 1): Message {
  return {
    id, role: 'assistant', text: '检查中', phase: 'commentary',
    completedAtMs: new Date(2027, 0, day, hour, minute).getTime(),
  }
}

test('整点与半点后只标第一条进展，跨日或长时间停顿后重新计算', () => {
  const times = progressTimes([
    progress('a', 9, 29), progress('b', 9, 30), progress('c', 9, 49),
    progress('d', 10, 0), progress('e', 10, 1),
    progress('f', 23, 59), progress('g', 0, 1, 2), progress('h', 0, 1, 3),
  ])
  expect(times).toEqual(new Set(['a', 'b', 'd', 'f', 'g', 'h']))
})

test('近期有最终回复时跳过整个时段，刚好满十分钟可以标注', () => {
  const times = progressTimes([
    { ...progress('final', 9, 58), phase: 'final_answer' },
    progress('a', 10, 2), progress('b', 10, 18),
    { ...progress('legacy', 10, 21), phase: undefined },
    progress('c', 10, 31),
  ], new Set(['legacy']))
  expect(times).toEqual(new Set(['c']))
})

test('无时间、空白、提问和工具消息不占用进展的标注位置', () => {
  const times = progressTimes([
    { ...progress('u', 11, 1), role: 'user' },
    { ...progress('t', 11, 2), role: 'activity' },
    { ...progress('q', 11, 3), questions: [{ title: '继续？', options: [] }] },
    { ...progress('n', 11, 4), completedAtMs: undefined },
    { ...progress('e', 11, 5), text: ' ' },
    { ...progress('a', 11, 6), phase: 'partial_answer' },
    progress('b', 11, 7),
  ])
  expect(times).toEqual(new Set(['a']))
})
