import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

const indxTarget = process.env.VITE_DEV_INDX_TARGET || 'http://127.0.0.1:8103'
const iamTarget = process.env.VITE_DEV_IAM_TARGET || 'http://127.0.0.1:8090'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: Number(process.env.VITE_DEV_PORT || 8104),
    proxy: {
      '/indx-api': {
        target: indxTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/indx-api/, ''),
      },
      '/iam-api': {
        target: iamTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/iam-api/, ''),
      },
    },
  },
})
