// 공통 레이아웃 (COM-01, docs/spec/functions.md 4-6)
// - 헤더(서비스명, 주요 메뉴, 코스피·코스닥, 설정 메뉴), 로그인 안내 바, 본문, 푸터(데이터 기준 시점, 면책 문구), 플로팅 챗봇 버튼
// - 데스크톱 기준 배치. 1039px 이하에서는 주요 메뉴가 헤더 둘째 줄로 내려감 (styles.css 6-3)
// - 본문 폭: 계정은 좁게(is-narrow)
// - 오프라인이면 헤더와 메뉴는 유지하고 본문에 오프라인 안내(Offline)
// - 새 비밀번호 설정이 필요하면 계정 화면으로 이동 (다른 API가 403 PASSWORD_CHANGE_REQUIRED라 다른 화면은 쓸 수 없음)
// - 새 버전이 배포되면 화면을 옮길 때 새로고침하고, 머무는 화면에는 UpdateNotice 표시
//   - 챗봇 창이 열려 있거나 쓰던 질문·기다리는 답변이 있을 때, 완료 안내가 떠 있을 때, 새 비밀번호를 정하는 중에는 미룸
// - 관심 업종을 고르지 않은 회원은 닫기 없는 SectorPickModal을 화면 위에 표시 (가입·로그인 직후)
//   - 계정 화면에서는 표시하지 않음: 로그인·가입 직후 홈 탭으로 이동한 뒤 표시
import { Link, Navigate, Outlet, useLocation } from 'react-router-dom'
import useAccountActions from '../account/useAccountActions.jsx'
import { useAuth } from '../auth.jsx'
import { APP_NAME } from '../brand.js'
import { useChat } from '../chat/chatContext.jsx'
import { Offline } from '../components/StatusView.jsx'
import useAppUpdate from '../hooks/useAppUpdate.js'
import useDataStatus from '../hooks/useDataStatus.js'
import useOnline from '../hooks/useOnline.js'
import ChatbotButton from './ChatbotButton.jsx'
import IndexTicker from './IndexTicker.jsx'
import SectorPickModal from '../news/SectorPickModal.jsx'
import SettingsMenu from './SettingsMenu.jsx'
import TabBar from './TabBar.jsx'
import UpdateNotice from './UpdateNotice.jsx'
import { useToast } from '../toast.jsx'

const DISCLAIMER = '공개 자료를 정리해 보여 주는 서비스이며 매수·매도나 종목을 권하지 않아요. 최종 판단은 본인에게 있어요.'

export default function AppLayout() {
  const { isLoggedIn, mustChangePassword, sectorRequired, sectorChosen } = useAuth()
  const accountActions = useAccountActions()
  const online = useOnline()
  const dataStatus = useDataStatus()
  const location = useLocation()
  const { open: chatOpen, draftRef } = useChat()
  const { toastRef } = useToast()
  const update = useAppUpdate(chatOpen || draftRef.current || toastRef.current || mustChangePassword)

  const isAccount = location.pathname === '/account'

  if (mustChangePassword && !isAccount) return <Navigate to="/account" replace />

  return (
    <div className="shell">
      <header className="header">
        <Link to="/home" className="brand">
          {APP_NAME}
        </Link>
        <TabBar />
        <div className="header-right">
          <IndexTicker />
          <SettingsMenu actions={accountActions} />
        </div>
      </header>

      {/* 계정 화면에는 같은 버튼이 있어 표시하지 않음 */}
      {!isLoggedIn && !isAccount && (
        <div className="login-bar" role="status">
          <span>로그인하면 관심 업종 리포트와 챗봇을 쓸 수 있어요</span>
          {/* 계정 화면으로 이동하며 로그인·가입 모달을 바로 열기 */}
          <Link to="/account?auth=login" className="login-link">
            로그인
          </Link>
        </div>
      )}

      <main className={isAccount ? 'content is-narrow' : 'content'}>{!update.reloading && (online ? <Outlet /> : <Offline />)}</main>

      <footer className="footer">
        {/* 데이터 기준 시점 (COM-03). 수집이 늦어지면 기준일 강조 + "갱신 지연" */}
        {dataStatus?.base_date && (
          <p className={dataStatus.stale ? 'data-as-of stale' : 'data-as-of'}>
            <span className="nowrap">데이터 기준: {dataStatus.base_date}</span>
            {dataStatus.stale && <span className="tag is-bad">갱신 지연</span>}
          </p>
        )}
        <p>{DISCLAIMER}</p>
      </footer>

      {sectorRequired && !isAccount && <SectorPickModal onDone={sectorChosen} />}

      {accountActions.modals}

      <UpdateNotice ready={update.ready} />
      <ChatbotButton />
    </div>
  )
}
