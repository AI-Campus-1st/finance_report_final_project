// 앱 틀(F-45): 주소별 화면 연결 (react-router-dom)
// - 모든 화면은 AppLayout(헤더와 메뉴, 푸터, 챗봇 버튼) 안에 표시
// - "/"나 없는 주소로 들어오면 첫 화면인 홈 탭(/home)으로 이동
import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import AnalystPage from './analyst/AnalystPage.jsx'
import { AuthProvider } from './auth.jsx'
import { ChatProvider } from './chat/chatContext.jsx'
import { Loading } from './components/StatusView.jsx'
import AppLayout from './layout/AppLayout.jsx'
import AccountPage from './pages/AccountPage.jsx'
import HomePage from './pages/HomePage.jsx'
import ReportPage from './reports/ReportPage.jsx'
import SectorPage from './sectors/SectorPage.jsx'
import SectorsPage from './sectors/SectorsPage.jsx'
import { ToastProvider } from './toast.jsx'
import WatchlistPage from './watchlist/WatchlistPage.jsx'

// 업종 대장주 비교: 차트 라이브러리(Recharts)가 커서 이 화면에 들어올 때만 내려받음 (React.lazy 지연 로딩)
const PeersPage = lazy(() => import('./peers/PeersPage.jsx'))

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route
              element={
                <ChatProvider>
                  <AppLayout />
                </ChatProvider>
              }
            >
              <Route index element={<Navigate to="/home" replace />} />
              <Route path="home" element={<HomePage />} />
              <Route path="reports/:id" element={<ReportPage />} />
              <Route path="sectors" element={<SectorsPage />} />
              <Route path="sectors/:name" element={<SectorPage />} />
              <Route path="analyst" element={<AnalystPage />} />
              <Route path="watchlist" element={<WatchlistPage />} />
              <Route
                path="stocks/:code/peers"
                element={
                  <Suspense fallback={<Loading />}>
                    <PeersPage />
                  </Suspense>
                }
              />
              <Route path="account" element={<AccountPage />} />
              <Route path="*" element={<Navigate to="/home" replace />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </AuthProvider>
  )
}
