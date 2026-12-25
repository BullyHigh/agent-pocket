// Android's download manager may bypass the service worker. Fetch the file here
// and give the browser a local blob, never an authenticated URL.
document.addEventListener(
  'click',
  async (event) => {
    const link = event.target.closest?.('a[download]')
    if (!link) return
    const url = new URL(link.href)
    if (url.origin !== location.origin || !url.pathname.startsWith('/api/'))
      return
    event.preventDefault()
    event.stopImmediatePropagation()
    try {
      const response = await fetch(url, {
        redirect: 'error',
        credentials: 'omit',
      })
      if (!response.ok) throw new Error()
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await response.blob())
      a.download = link.download
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 60000)
    } catch {
      alert('附件下载失败，请检查连接和浏览器授权。')
    }
  },
  true,
)
