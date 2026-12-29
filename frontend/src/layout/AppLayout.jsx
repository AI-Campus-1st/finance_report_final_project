// SCR-00 공통 레이아웃
// - 헤더(서비스명, 주요 메뉴, 계정 설정 톱니바퀴 버튼), 로그인 안내 바, 본문, 푸터(데이터 기준 시점, 면책 문구), 플로팅 챗봇 버튼
// - 데스크톱 기준 배치. 1039px 이하에서는 주요 메뉴가 헤더 둘째 줄로 내려감 (styles.css 6-3)
// - 본문 폭: 표와 차트가 중심인 대장주 비교는 넓게(is-wide), 계정은 좁게(is-narrow)
// - 오프라인이면 헤더와 메뉴는 유지하고 본문에 UI-OFFLINE 안내
// - 새 비밀번호 설정(POP-08)이 필요하면 계정 화면으로 이동 (다른 API가 403 PASSWORD_CHANGE_REQUIRED라 다른 화면은 쓸 수 없음)
// - 관심 업종을 고르지 않은 회원은 닫기 없는 POP-12를 화면 위에 표시 (가입·로그인 직후)
//   - 계정 화면에서는 표시하지 않음: 로그인·가입 직후 홈 탭으로 이동한 뒤 표시
import { Link, Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth.jsx'
import { APP_NAME } from '../brand.js'
import { IconSettings } from '../components/icons.jsx'
import { Offline } from '../components/StatusView.jsx'
import useDataStatus from '../hooks/useDataStatus.js'
import useOnline from '../hooks/useOnline.js'
import ChatbotButton from './ChatbotButton.jsx'
import SectorPickModal from '../news/SectorPickModal.jsx'
import TabBar from './TabBar.jsx'

const DISCLAIMER = '공개 자료를 정리해 보여 주는 서비스이며 매수·매도나 종목을 권하지 않아요. 최종 판단은 본인에게 있어요.'

export default function AppLayout() {
  const { isLoggedIn, mustChangePassword, sectorRequired, sectorChosen } = useAuth()
  const online = useOnline()
  const dataStatus = useDataStatus()
  const location = useLocation()

  const isAccount = location.pathname === '/account'
  const isWide = location.pathname.startsWith('/stocks/')

  if (mustChangePassword && !isAccount) return <Navigate to="/account" replace />

  return (
    <div className={isWide ? 'shell is-wide' : 'shell'}>
      <header className="header">
        <Link to="/home" className="brand">
          {APP_NAME}
        </Link>
        <TabBar />
        <div className="header-right">
          <Link to="/account" className="button icon-button" aria-label="계정 설정">
            <IconSettings />
          </Link>
        </div>
      </header>

      {/* 계정 화면에는 같은 버튼이 있어 표시하지 않음 */}
      {!isLoggedIn && !isAccount && (
        <div className="login-bar" role="status">
          <span>로그인하면 관심 업종 리포트와 챗봇을 쓸 수 있어요</span>
          {/* 계정 화면으로 이동하며 POP-01 로그인·가입 모달을 바로 열기 */}
          <Link to="/account?auth=login" className="login-link">
            로그인
          </Link>
        </div>
      )}

      <main className={isAccount ? 'content is-narrow' : 'content'}>{online ? <Outlet /> : <Offline />}</main>

      <footer className="footer">
        {/* SCR-00-E05 데이터 기준 시점. 수집이 늦어지면 UI-STALE: 기준일 강조 + "갱신 지연" */}
        {dataStatus?.base_date && (
          <p className={dataStatus.stale ? 'data-as-of stale' : 'data-as-of'}>
            <span className="nowrap">데이터 기준: {dataStatus.base_date}</span>
            {dataStatus.stale && <span className="tag is-bad">갱신 지연</span>}
          </p>
        )}
        <p>{DISCLAIMER}</p>
      </footer>

      {sectorRequired && !isAccount && <SectorPickModal onDone={sectorChosen} />}

      <ChatbotButton />
    </div>
  )
}
