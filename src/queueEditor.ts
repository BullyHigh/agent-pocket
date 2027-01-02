import { computed, ref, watch, type Ref } from 'vue'
import { ApiError, type Client, type QueueItem, type Thread } from './api'

interface Options {
  thread: Readonly<Ref<Pick<Thread, 'id' | 'turn' | 'queue'> | undefined>>
  change: Client['changeQueue']
  disabled?: Readonly<Ref<boolean>>
  refresh?: () => Promise<void>
  denied?: (error: ApiError) => void
}

export interface QueueEditor {
  files: string[]
  saving: boolean
  warning: string
  canSave: boolean
  cancel(): void
  save(): Promise<void>
}

// Only switch the textarea binding. The regular draft and its attachments
// stay in their own stores, even while the queue refreshes in the background.
export function useQueueEditor(draft: Ref<string>, options: Options) {
  const edit = ref<QueueItem & { saving: boolean; error: string }>()
  const composerText = computed({
    get: () => edit.value?.text ?? draft.value,
    set(value: string) {
      if (edit.value) edit.value.text = value
      else draft.value = value
    },
  })
  function beginEdit(item: QueueItem) {
    edit.value = { ...item, saving: false, error: '' }
  }
  function cancel() {
    if (!edit.value?.saving) edit.value = undefined
  }
  watch(() => options.thread.value?.id, () => { edit.value = undefined })

  const editor = computed<QueueEditor | undefined>(() => {
    const state = edit.value
    if (!state) return
    const queue = options.thread.value?.queue
    let warning = ''
    if (!queue) warning = '暂时无法核对原消息，请稍候。'
    else if (!queue.items.some(m => m.id === state.id && m.version === state.version))
      warning = '原消息已变化或出队，请复制需要保留的文字。'
    return {
      files: state.files,
      saving: state.saving,
      warning: state.saving ? '' : warning || state.error,
      canSave: !state.saving && !options.disabled?.value && !warning &&
        (!!state.text.trim() || state.files.length > 0),
      cancel,
      save,
    }
  })

  async function save() {
    const state = edit.value
    const thread = options.thread.value
    if (!state || !thread || !editor.value?.canSave) return
    state.saving = true
    state.error = ''
    try {
      await options.change({
        id: thread.id, turn: thread.turn, action: 'edit',
        item: state.id, version: state.version, text: state.text,
      })
      if (edit.value === state) edit.value = undefined
    } catch (e) {
      if (edit.value !== state) return
      if (e instanceof ApiError && [401, 403].includes(e.code))
        return options.denied?.(e)
      state.error = e instanceof ApiError ? e.message : '修改结果未确认，请核对队列。'
    } finally {
      if (options.thread.value?.id === thread.id) await options.refresh?.()
      state.saving = false
    }
  }
  return { editor, composerText, beginEdit }
}
