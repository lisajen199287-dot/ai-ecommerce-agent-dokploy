import { defineConfig } from 'vite';
import { designExportsPlugin } from './server/design-exports.mjs';
import { fileURLToPath } from 'node:url';

export default defineConfig({
  // One bundle supports dedicated origins and gateway subdirectories.
  base: './',
  plugins: [designExportsPlugin()],
  // The same browser can be shared by several colleagues.
  define: {
    sessionStorage: 'globalThis.aiecTabStorage',
    'window.sessionStorage': 'globalThis.aiecTabStorage',
    localStorage: 'globalThis.aiecBrowserStorage',
    'window.localStorage': 'globalThis.aiecBrowserStorage',
  },
  preview: { host: '127.0.0.1', port: 5175, strictPort: true },
  server: {
    proxy: { '/__aiec': { target: 'http://127.0.0.1:8787', changeOrigin: true, rewrite: path => path.replace(/^\/__aiec/, '') } },
    host: '127.0.0.1',
    port: 5175,
    strictPort: true,
    fs: {
      allow: [
        fileURLToPath(new URL('.', import.meta.url)),
      ],
    },
  },
  build: { target: 'es2022' },
});
