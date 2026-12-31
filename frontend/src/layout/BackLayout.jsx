// 리포트를 보는 화면의 공통 틀 (COM-01): 본문 위에 [뒤로가기] 표시. 불러오는 중, 오류, 로그인 안내에서도 표시
// - 앱 안에서 이동해 왔으면 이전 화면으로, 링크로 바로 열어 이전 화면이 없으면 상위 화면으로 이동
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { IconBack } from '../components/icons.jsx'

function parentPath(pathname) {
  if (pathname.startsWith('/sectors/')) return '/sectors'
  if (pathname.startsWith('/reports/stocks/') || pathname.startsWith('/watchlist/')) return '/watchlist'
  if (/^\/reports\/[^/]+\/relations\/?$/.test(pathname)) return pathname.replace(/\/relations\/?$/, '')
  return '/home'
}

export default function BackLayout() {
  const navigate = useNavigate()
  const { pathname } = useLocation()

  function goBack() {
    // idx: 라우터가 방문 기록에 적어 두는 순서. 0이면 이 탭에서 앱을 처음 연 화면이라 뒤로 가면 앱을 벗어남
    if (window.history.state?.idx > 0) navigate(-1)
    else navigate(parentPath(pathname), { replace: true })
  }

  return (
    <>
      <button type="button" className="back-button" onClick={goBack}>
        <IconBack />
        뒤로가기
      </button>
      <Outlet />
    </>
  )
}
