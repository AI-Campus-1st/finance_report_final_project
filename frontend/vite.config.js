// 개발 서버: /api 요청을 FastAPI(8000)로 전달
// PWA(COM-01): Web App Manifest와 서비스 워커를 vite-plugin-pwa로 생성
// - 서비스 워커는 앱 틀·정적 파일(빌드 결과)만 미리 캐시
// - /api 응답은 캐시하지 않음 (항상 서버 기준)
// - 새 버전 배포 시 서비스 워커 자동 갱신(autoUpdate). 열려 있는 화면에 반영하는 시점은 src/hooks/useAppUpdate.js
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'
import { APP_NAME } from './src/brand.js'

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      injectRegister: false, // 등록과 새 버전 확인은 src/appUpdate.js
      includeAssets: ['icons/apple-touch-icon.png'],
      manifest: {
        name: APP_NAME,
        short_name: APP_NAME,
        description: '공시·주가·뉴스를 연결한 산업·종목 분석 리포트',
        lang: 'ko',
        start_url: '/home',
        scope: '/',
        display: 'standalone',
        // 상태 바·시작 화면도 앱 바탕(--canvas)과 같은 흰색
        background_color: '#ffffff',
        theme_color: '#ffffff',
        icons: [
          { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
          { src: '/icons/icon-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        // 새 버전을 다 내려받으면 바로 교체. injectRegister가 false이면 autoUpdate여도 자동으로 켜지지 않으므로 지우지 않음
        skipWaiting: true,
        clientsClaim: true,
        globPatterns: ['**/*.{js,css,html,webp,png,svg}'],
        globIgnores: ['**/*Chart-*.js'], // 차트 코드와 공용 Recharts 파일은 차트가 있는 리포트를 열 때만 내려받음
        navigateFallback: '/index.html',
        navigateFallbackDenylist: [/^\/api\//],
        runtimeCaching: [],
      },
    }),
  ],
  server: {
    port: 5173,
    proxy: { '/api': 'http://localhost:8000' },
  },
})
