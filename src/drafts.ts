import { ref, watch, type Ref } from 'vue'

// Separate keys let two tabs edit different conversations without losing changes.
export function useDrafts(chosen: Ref<string>, busy: Ref<boolean>) {
  const drafts = ref<Record<string, string>>({})
  const storageError = ref(false)
  let prefix = ''
  let saved: Record<string, string> = {}
  let directory = ''

  function restore(scope: string, projects: string[]) {
    prefix = scope ? 'draft.' + scope + '.' : ''
    directory = ''
    saved = {}
    storageError.value = false
    if (prefix) {
      try {
        for (const key of Object.keys(localStorage)) {
          if (!key.startsWith(prefix)) continue
          const id = key.slice(prefix.length)
          if (id !== 'new' && !/^[a-f0-9-]{36}$/i.test(id)) continue
          const value = localStorage.getItem(key)
          if (!value) continue
          if (id !== 'new') saved[id] = value
          else {
            const entry = JSON.parse(value)
            if (typeof entry?.text !== 'string') continue
            saved.new = entry.text
            if (projects.includes(entry.project)) directory = entry.project
          }
        }
      } catch {
        storageError.value = true
      }
    }
    drafts.value = { ...saved }
    chosen.value = directory
  }

  // Steering clears the editor optimistically. Wait for confirmation before
  // removing its durable copy, including when the network drops mid-request.
  watch([drafts, chosen, busy], () => {
    if (!prefix || busy.value) return
    const current = drafts.value
    try {
      for (const id of new Set([...Object.keys(saved), ...Object.keys(current)])) {
        if (saved[id] === current[id] && (id !== 'new' || directory === chosen.value)) continue
        if (!current[id]) localStorage.removeItem(prefix + id)
        else localStorage.setItem(prefix + id, id === 'new'
          ? JSON.stringify({ text: current.new, project: chosen.value })
          : current[id])
      }
      saved = { ...current }
      directory = chosen.value
      storageError.value = false
    } catch {
      storageError.value = true
    }
  }, { deep: true })
  return { drafts, restore, storageError }
}
