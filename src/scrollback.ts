import {
  onBeforeUnmount,
  shallowReactive,
  type ObjectDirective,
  type Ref,
} from 'vue'

// Leave a measured slot per message so that both scrolling and search can
// address an unmounted row. Only the current thread keeps these slots.
export function useScrollback(feed: Ref<HTMLElement | undefined>) {
  const heights = shallowReactive(new Map<string, number>())
  let observer: IntersectionObserver | undefined
  const row: ObjectDirective<HTMLElement> = {
    mounted(el) {
      observer ??= new IntersectionObserver(
        (entries) => {
          for (const { target, isIntersecting } of entries) {
            if (target.parentElement !== feed.value) continue
            if (isIntersecting) heights.delete(target.id)
            else if (
              !document.hidden &&
              !heights.has(target.id) &&
              !target.querySelector('dialog[open]')
            ) {
              const height = target.getBoundingClientRect().height
              if (height > 0) heights.set(target.id, height)
            }
          }
        },
        { root: feed.value, rootMargin: `${2 * window.innerHeight}px 0px` },
      )
      observer.observe(el)
    },
    unmounted(el) {
      observer?.unobserve(el)
      heights.delete(el.id)
    },
  }
  function clear() {
    observer?.disconnect()
    observer = undefined
    heights.clear()
  }
  onBeforeUnmount(clear)
  return { heights, row, clear }
}

// Capture at response time: the reader may have moved during the request.
export function pinReadingPosition(feed: HTMLElement) {
  const edge = feed.getBoundingClientRect().top
  const anchor = Array.from(feed.children).find(
    (el) =>
      el.classList.contains('chat-row') &&
      el.getBoundingClientRect().bottom > edge,
  )
  const top = anchor?.getBoundingClientRect().top
  const remaining = feed.scrollHeight - feed.scrollTop
  return () => {
    if (anchor?.isConnected && top !== undefined) {
      feed.scrollTop += anchor.getBoundingClientRect().top - top
    } else {
      // A tool group can merge across the page boundary and replace the
      // anchor. Use the absolute distance in case Chrome also adjusted it.
      feed.scrollTop = feed.scrollHeight - remaining
    }
  }
}
