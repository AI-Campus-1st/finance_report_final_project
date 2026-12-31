// 계정 화면 (ACC-01~ACC-03, docs/spec/functions.md 4-5)
// - 비로그인: 안내, [로그인] [가입] → LoginModal
// - 헤더의 설정 메뉴가 같은 기능을 제공해 메뉴에서는 이 화면으로 오지 않음. 로그인·가입 링크, 새 비밀번호 설정, 주소로 직접 열 때 사용
// - 로그인: 닉네임, [비밀번호 변경] [관심 업종 변경] [로그아웃] [회원탈퇴] (useAccountActions)
// - 로그인 성공 후: 임시 비밀번호면 NewPasswordModal → 홈 탭
// - 주소에 ?auth=login 또는 ?auth=signup이 있으면 LoginModal을 바로 열기 (로그인 안내 바, 챗봇 잠금 안내 등)
// - 새 비밀번호 설정이 필요한 상태로 들어오면(새로고침 등) NewPasswordModal을 임시 비밀번호 입력란과 함께 열기
import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import AccountHead from '../account/AccountHead.jsx'
import LoginModal from '../account/LoginModal.jsx'
import NewPasswordModal from '../account/NewPasswordModal.jsx'
import useAccountActions from '../account/useAccountActions.jsx'
import { useAuth } from '../auth.jsx'
import { IconChevron } from '../components/icons.jsx'

export default function AccountPage() {
  const { user, isLoggedIn, mustChangePassword, logIn, passwordChanged } = useAuth()
  const actions = useAccountActions()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  // 지금 열린 모달 하나만 기억: { type: 'login' | 'newPassword', ... }
  const [modal, setModal] = useState(null)

  // 주소에 ?auth=가 있고 비로그인이면 LoginModal 열기
  // - 계정 화면에 있는 상태에서 로그인 안내 바를 눌러도 열리도록 처음 한 번이 아니라 주소가 바뀔 때마다 확인
  // - 연 뒤에는 ?auth=를 지워 새로고침·뒤로 가기 때 다시 열리지 않게 함
  useEffect(() => {
    const auth = searchParams.get('auth')
    if (auth !== 'login' && auth !== 'signup') return
    if (!isLoggedIn) setModal({ type: 'login', tab: auth })
    setSearchParams({}, { replace: true })
  }, [searchParams, setSearchParams, isLoggedIn])

  // 로그인 직후가 아닌데 새 비밀번호 설정이 필요하면 NewPasswordModal (임시 비밀번호는 모르므로 입력받음)
  useEffect(() => {
    if (mustChangePassword) setModal((m) => (m?.type === 'newPassword' ? m : { type: 'newPassword' }))
  }, [mustChangePassword])

  const close = () => setModal(null)

  function handleLoggedIn({ nickname, mustChangePassword: mustChange, password }) {
    logIn(nickname, mustChange)
    if (mustChange) setModal({ type: 'newPassword', tempPassword: password })
    else navigate('/home')
  }

  return (
    <section className="page">
      <h1 className="page-title">계정</h1>

      {isLoggedIn ? (
        <AccountHead user={user} />
      ) : (
        <p>로그인하면 관심 업종과 관심 종목을 저장할 수 있어요</p>
      )}

      {isLoggedIn ? (
        <>
          <ul className="list">
            <li>
              <button type="button" className="list-row" onClick={actions.changePassword}>
                <span className="list-title">비밀번호 변경</span>
                <IconChevron />
              </button>
            </li>
            <li>
              <button type="button" className="list-row" onClick={actions.changeSector}>
                <span className="list-title">관심 업종 변경</span>
                <IconChevron />
              </button>
            </li>
          </ul>
          <div className="actions">
            <button type="button" onClick={actions.logOut} disabled={actions.busy}>
              로그아웃
            </button>
            <button type="button" className="danger" onClick={actions.withdraw}>
              회원탈퇴
            </button>
          </div>
        </>
      ) : (
        <div className="actions">
          <button type="button" className="primary" onClick={() => setModal({ type: 'login', tab: 'login' })}>
            로그인
          </button>
          <button type="button" onClick={() => setModal({ type: 'login', tab: 'signup' })}>
            가입
          </button>
        </div>
      )}

      {modal?.type === 'login' && <LoginModal initialTab={modal.tab} onClose={close} onDone={handleLoggedIn} />}
      {modal?.type === 'newPassword' && (
        <NewPasswordModal
          tempPassword={modal.tempPassword}
          onDone={() => {
            passwordChanged()
            close()
            navigate('/home')
          }}
        />
      )}
      {actions.modals}
    </section>
  )
}
