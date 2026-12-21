import type { PermissionChoice } from './api'

export const presets = [
  {
    name: '只读',
    note: '仅查看文件，不能写入',
    choice: { sandbox: 'readOnly', approval: 'never' },
  },
  {
    name: '请求审批',
    note: '可改工作区文件，越界前询问你',
    choice: { sandbox: 'workspaceWrite', approval: 'manual' },
  },
  {
    name: '代我审批',
    note: '可改工作区文件，Codex 代审适用请求',
    choice: { sandbox: 'workspaceWrite', approval: 'auto' },
  },
  {
    name: '完全访问',
    note: '可改工作区外文件并联网，无需审批',
    choice: { sandbox: 'dangerFullAccess', approval: 'never' },
  },
] as const satisfies readonly {
  name: string
  note: string
  choice: Required<PermissionChoice>
}[]

export function presetName(sandbox?: string, approval?: string) {
  return presets.find(({ choice }) =>
    choice.sandbox === sandbox && choice.approval === approval,
  )?.name
}
