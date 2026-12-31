import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => ({
  // x11vnc doesn't need H.264. noVNC awaits an optional hardware decoder
  // probe at module load, and some mobile decoders never finish it.
  optimizeDeps: { exclude: ['@novnc/novnc'] },
  plugins: [
    vue(),
    {
      name: 'novnc-x11vnc',
      transform(code, id) {
        if (id.endsWith('/@novnc/novnc/core/util/browser.js'))
          return code.replace('await _checkWebCodecsH264DecodeSupport()', 'false')
        if (id.endsWith('/@novnc/novnc/core/input/gesturehandler.js')) {
          // noVNC 1.7 leaves a fired two-finger timer marked as pending.
          // Its next tap is then discarded as an unfinished gesture.
          return code.replace('_twoTouchTimeout() {', '_twoTouchTimeout() { this._twoTouchTimeoutId = null;')
        }
        if (id.endsWith('/@novnc/novnc/core/util/events.js')) {
          // The modal/fullscreen canvas sits above noVNC's mouse overlay and
          // stops mouseup bubbling. Release capture before it reaches the canvas.
          return code.replaceAll("EventListener('mouseup', _captureProxy)", "EventListener('mouseup', _captureProxy, true)")
        }
      },
    },
  ],
  base: mode === 'demo' ? '/demo/' : '/',
  build: {
    outDir: mode === 'demo' ? 'dist-demo' : 'dist',
    license: { fileName: 'THIRD_PARTY_NOTICES.txt' },
  },
}))
