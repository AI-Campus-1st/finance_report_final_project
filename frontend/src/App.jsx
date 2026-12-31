// 앱 틀(COM-01): 주소별 화면 연결 (react-router-dom)
// - 모든 화면은 AppLayout(헤더와 메뉴, 푸터, 챗봇 버튼) 안에 표시
// - "/"나 없는 주소로 들어오면 첫 화면인 홈 탭(/home)으로 이동
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './auth.jsx'
import CalendarPage from './calendar/CalendarPage.jsx'
import { ChatProvider } from './chat/chatContext.jsx'
import AppLayout from './layout/AppLayout.jsx'
import BackLayout from './layout/BackLayout.jsx'
import AccountPage from './pages/AccountPage.jsx'
import HomePage from './pages/HomePage.jsx'
import RelationPage from './reports/RelationPage.jsx'
import ReportPage from './reports/ReportPage.jsx'
import StockReportEntry from './reports/StockReportEntry.jsx'
import SectorPage from './sectors/SectorPage.jsx'
import SectorsPage from './sectors/SectorsPage.jsx'
import { ToastProvider } from './toast.jsx'
import WatchlistPage from './watchlist/WatchlistPage.jsx'
import WatchlistReportPage from './watchlist/WatchlistReportPage.jsx'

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
              <Route path="sectors" element={<SectorsPage />} />
              <Route element={<BackLayout />}>
                <Route path="reports/:id" element={<ReportPage />} />
                <Route path="reports/:id/relations" element={<RelationPage />} />
                <Route path="reports/stocks/:code" element={<StockReportEntry />} />
                <Route path="sectors/:name" element={<SectorPage />} />
                <Route path="watchlist/report" element={<WatchlistReportPage />} />
              </Route>
              <Route path="calendar" element={<CalendarPage />} />
              <Route path="watchlist" element={<WatchlistPage />} />
              <Route path="account" element={<AccountPage />} />
              <Route path="*" element={<Navigate to="/home" replace />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </AuthProvider>
  )
}
