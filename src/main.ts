import { createApp } from 'vue'
import App from './App.vue'
import 'highlight.js/styles/github.css'
import './style.css'
createApp(App).mount('#app')

// Keep gateway login redirects network-only on Cloudflare deployments.
if (
  import.meta.env.MODE === 'production' &&
  'serviceWorker' in navigator &&
  (location.hostname.endsWith('.ts.net') || location.hostname === '127.0.0.1')
) {
  navigator.serviceWorker.register('/sw.js').catch(() => {
    // A failed install leaves normal online startup available.
  })
}
