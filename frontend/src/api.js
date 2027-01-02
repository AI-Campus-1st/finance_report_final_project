// Backend API 호출
// - 로그인은 세션 쿠키(HttpOnly, 이름은 backend/app/auth.py)로 유지. 같은 주소(/api)로 보내는 요청에는 브라우저가 쿠키를 자동으로 붙임
// - 오류 응답 {"error": {"code", "message"}}를 Error로 바꿔 화면에서 message 표시
// - 로그인이 풀렸거나(401 UNAUTHORIZED) 새 비밀번호 설정이 필요하면(403 PASSWORD_CHANGE_REQUIRED)
//   AUTH_EVENT를 알려 로그인 상태(auth.jsx)가 계정 정보를 다시 조회

export const AUTH_EVENT = 'app:auth-changed'
const AUTH_CODES = new Set(['UNAUTHORIZED', 'PASSWORD_CHANGE_REQUIRED'])

async function request(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  })
  const body = await res.json().catch(() => null)
  if (!res.ok) {
    const error = new Error(body?.error?.message || '요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요')
    error.code = body?.error?.code
    error.status = res.status
    if (AUTH_CODES.has(error.code)) window.dispatchEvent(new Event(AUTH_EVENT))
    throw error
  }
  return body
}

export const api = {
  dataStatus: () => request('/api/data-status'),
  marketIndices: () => request('/api/market/indices'),
  calendar: (month) => request(`/api/calendar?${new URLSearchParams({ month })}`), // 금융 캘린더 (CAL-01)

  // 관심 종목의 애널리스트 의견 (WAT-02)
  analystStock: (code) => request(`/api/analyst/stocks/${encodeURIComponent(code)}`),

  // 계정
  signup: (nickname, password) =>
    request('/api/auth/signup', { method: 'POST', body: JSON.stringify({ nickname, password }) }),
  login: (nickname, password) =>
    request('/api/auth/login', { method: 'POST', body: JSON.stringify({ nickname, password }) }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  account: () => request('/api/me/account'),
  changePassword: (currentPassword, newPassword) =>
    request('/api/me/password', {
      method: 'PUT',
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    }),
  withdraw: () => request('/api/me', { method: 'DELETE' }),

  // 관심 종목 (WAT-01)
  searchStocks: (q, offset = 0) => request(`/api/stocks/search?${new URLSearchParams({ q, offset })}`),
  watchlist: () => request('/api/me/watchlist'),
  addWatchlist: (stockCode) => request('/api/me/watchlist', { method: 'POST', body: JSON.stringify({ stock_code: stockCode }) }),
  removeWatchlist: (stockCode) => request(`/api/me/watchlist/${stockCode}`, { method: 'DELETE' }),
  openWatchlistReport: () => request('/api/me/watchlist/report', { method: 'POST' }), // 종합 리포트 (WAT-03)
  watchlistQuotes: () => request('/api/me/watchlist/quotes'), // 종목코드별 현재가와 등락률
  watchlistSectorTrends: () => request('/api/me/watchlist/sector-trends'),

  // 챗봇 (CHT-01~CHT-05)
  // webSearch: 근거 없음 답변의 [일반 정보 찾아보기] 버튼 요청
  // reportId: 질문 기준 리포트. 없으면 null
  chatAsk: (question, { webSearch = false, reportId = null } = {}) =>
    request('/api/chat', { method: 'POST', body: JSON.stringify({ question, web_search: webSearch, report_id: reportId }) }),
  chatHistory: () => request('/api/chat/history'),
  clearChatHistory: () => request('/api/chat/history', { method: 'DELETE' }),

  // 리포트: 홈 카드 (HOM-01·HOM-02), 상세 (RPT-01·RPT-02)
  openStockReport: (code, signal) =>
    request('/api/reports/stocks/' + encodeURIComponent(code), { method: 'POST', signal }),
  reportsToday: () => request('/api/reports/today'),
  report: (reportId) => request(`/api/reports/${reportId}`),
  stockQuote: (reportId) => request(`/api/reports/${reportId}/quote`), // 종목 리포트의 실시간 시세와 핵심 지표 (RPT-06)
  similarCases: (reportId, signal) => request(`/api/reports/${reportId}/similar-cases`, { signal }),
  // 산업군 화면 (RPT-04·RPT-05)
  sectorsOverview: () => request('/api/sectors/overview'),
  sectorNewsCounts: () => request('/api/sectors/news-counts'),
  sectorFolder: () => request('/api/me/sector-folder'),
  addToSectorFolder: (name) => request(`/api/me/sector-folder/${encodeURIComponent(name)}`, { method: 'PUT' }),
  removeFromSectorFolder: (name) => request(`/api/me/sector-folder/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  sectorReports: (sectorName) => request(`/api/reports?${new URLSearchParams({ sector_name: sectorName })}`),
  // 관심 업종 (ACC-03): 업종 목록, 선택한 업종 조회·변경
  sectors: () => request('/api/sectors'),
  mySector: () => request('/api/me/sector'),
  setMySector: (sectorName) =>
    request('/api/me/sector', { method: 'PUT', body: JSON.stringify({ sector_name: sectorName }) }),
}
