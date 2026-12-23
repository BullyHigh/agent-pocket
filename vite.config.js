import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => ({
  plugins: [vue()],
  base: mode === 'demo' ? '/demo/' : '/',
  build: {
    outDir: mode === 'demo' ? 'dist-demo' : 'dist',
    license: { fileName: 'THIRD_PARTY_NOTICES.txt' },
  },
}))
