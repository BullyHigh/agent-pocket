// RFB reports pixels, not which controls accept text. Look only on the tapped
// line, for a short time, for a narrow caret blinking on an otherwise still row.
function blink(before: ImageData, after: ImageData) {
  const { width, data } = after
  let left = width, right = -1, top = after.height, bottom = -1, count = 0
  for (let i = 0; i < data.length; i += 4) {
    if (Math.abs(data[i] - before.data[i]) < 48 &&
        Math.abs(data[i + 1] - before.data[i + 1]) < 48 &&
        Math.abs(data[i + 2] - before.data[i + 2]) < 48) continue
    const x = (i / 4) % width, y = Math.floor(i / 4 / width)
    left = Math.min(left, x)
    right = Math.max(right, x)
    if (right - left >= 4) return
    top = Math.min(top, y)
    bottom = y
    count++
  }
  const height = bottom - top + 1
  if (height >= 10 && height <= 84 && count >= height)
    return { x: (left + right) / 2, y: (top + bottom) / 2 }
}

export function watchCaret(
  canvas: HTMLCanvasElement, clientY: number, done: (position?: { u: number, v: number }) => void,
) {
  const rect = canvas.getBoundingClientRect()
  const top = Math.round((clientY - rect.top) * canvas.height / rect.height) - 64
  const ctx = canvas.getContext('2d')
  let previous: ImageData | undefined
  let samples = 0
  const timer = window.setInterval(() => {
    let current: ImageData | undefined
    try {
      current = ctx?.getImageData(0, top, canvas.width, 128)
    } catch {
      // Browsers that block canvas readback can still use the keyboard button.
    }
    const found = previous && current && blink(previous, current)
    if (!current || found || ++samples >= 6) {
      clearInterval(timer)
      done(found && { u: found.x / canvas.width, v: (top + found.y) / canvas.height })
    }
    previous = current
  }, 200)
  return () => clearInterval(timer)
}
