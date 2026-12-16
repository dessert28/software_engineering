import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    // Windows 上 Node 默认把 localhost 解析成 IPv6 ::1，
    // 而 start.bat 打开的是 127.0.0.1，会连接被拒；显式绑定 IPv4。
    host: '127.0.0.1',
    port: 5173,
    // 前端只认 /api，开发期由 Vite 转发到后端，避免 CORS 来回折腾
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
