import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'

// Pin the HTML and its assets to the same build even during a deployment.
function appShell() {
  return {
    name: 'agent-pocket-app-shell',
    apply: 'build',
    enforce: 'post',
    generateBundle(_, bundle) {
      const files = {}
      for (const [name, file] of Object.entries(bundle)) {
        if (name !== 'index.html' && !/^assets\/[^/]+\.(js|css)$/.test(name))
          continue
        const hash = createHash('sha256')
          .update(file.type === 'chunk' ? file.code : file.source)
          .digest('base64')
        files[name === 'index.html' ? '/' : '/' + name] = 'sha256-' + hash
      }
      this.emitFile({
        type: 'asset',
        fileName: 'sw.js',
        source:
          'const files = ' +
          JSON.stringify(files) +
          '\n' +
          readFileSync(new URL('./src/sw.js', import.meta.url), 'utf8'),
      })
    },
  }
}
export default defineConfig(({ mode }) => ({
  plugins: [vue(), mode === 'production' && appShell()],
  base: mode === 'demo' ? '/demo/' : '/',
  build: {
    outDir: mode === 'demo' ? 'dist-demo' : 'dist',
    license: { fileName: 'THIRD_PARTY_NOTICES.txt' },
  },
}))
