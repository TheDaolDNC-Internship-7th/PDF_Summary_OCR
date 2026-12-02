import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 화면 정의서 기준 주소: http://localhost:3000. /api 요청은 FastAPI 백엔드(8000)로 전달한다.
// 백엔드가 HTTPS 면: API_URL=https://127.0.0.1:8000 (+ 자체서명 인증서면 NODE_EXTRA_CA_CERTS 또는 API_INSECURE=1, README 'HTTPS')
const API = process.env.API_URL ?? 'http://127.0.0.1:8000'
const secure = process.env.API_INSECURE !== '1'   // 1 이면 백엔드 인증서 검증 생략 (로컬 자체서명 전용)

export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1500 },   // pdf.js 포함 — 로컬 실행 앱이라 분할하지 않음
  server: {
    port: 3000,
    proxy: { '/api': { target: API, changeOrigin: true, secure, ws: true } },
  },
  preview: { port: 3000, proxy: { '/api': { target: API, changeOrigin: true, secure, ws: true } } },
})
