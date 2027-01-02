import type { Ref } from 'vue'

export const copyWarning = '复制受限，请长按选择文字'

export function useCodeCopy(warning: Ref<string>) {
  return async (e: MouseEvent) => {
    const btn = (e.target as Element).closest('button[data-copy]')
    if (!btn) return
    try {
      await navigator.clipboard.writeText(
        btn.parentElement?.querySelector('code')?.textContent || '',
      )
      btn.textContent = '已复制'
      setTimeout(() => (btn.textContent = '复制'), 1400)
    } catch {
      warning.value = copyWarning
    }
  }
}
