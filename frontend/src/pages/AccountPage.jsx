// 계정 화면 (ACC-01~ACC-03, docs/spec/functions.md 4-5)
// - 비로그인: 안내, [로그인] [가입] → LoginModal
// - 로그인: 닉네임, [비밀번호 변경](ChangePasswordModal) [관심 업종 변경](SectorPickModal) [로그아웃] [회원탈퇴](WithdrawModal)
// - 로그인 성공 후: 임시 비밀번호면 NewPasswordModal → 홈 탭
// - 주소에 ?auth=login 또는 ?auth=signup이 있으면 LoginModal을 바로 열기 (로그인 안내 바, 챗봇 잠금 안내 등)
// - 새 비밀번호 설정이 필요한 상태로 들어오면(새로고침 등) NewPasswordModal을 임시 비밀번호 입력란과 함께 열기
import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import ChangePasswordModal from '../account/ChangePasswordModal.jsx'
import LoginModal from '../account/LoginModal.jsx'
import NewPasswordModal from '../account/NewPasswordModal.jsx'
import WithdrawModal from '../account/WithdrawModal.jsx'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import { IconChevron } from '../components/icons.jsx'
import SectorPickModal from '../news/SectorPickModal.jsx'
import { useToast } from '../toast.jsx'

export default function AccountPage() {
  const { user, isLoggedIn, mustChangePassword, logIn, passwordChanged, sectorChosen, logOut } = useAuth()
  const { showToast } = useToast()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  // 지금 열린 모달 하나만 기억: { type: 'login' | 'newPassword' | 'withdraw' | 'password' | 'sector', ... }
  const [modal, setModal] = useState(null)
  const [busy, setBusy] = useState(false)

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

  // 지금 선택한 업종을 표시한 채 SectorPickModal 열기
  async function openSector() {
    try {
      const { sector_name: current } = await api.mySector()
      setModal({ type: 'sector', current })
    } catch (e) {
      showToast(e.message)
    }
  }

  async function handleLogout() {
    setBusy(true)
    try {
      await api.logout()
    } catch {
      // 서버 로그아웃이 실패해도 이 기기에서는 비로그인으로 전환
    }
    setBusy(false)
    logOut()
    navigate('/home')
  }

  function handleWithdrawn() {
    logOut()
    navigate('/home')
    showToast('탈퇴했어요. 그동안 함께해 주셔서 고마워요')
  }

  return (
    <section className="page">
      <h1 className="page-title">계정</h1>

      {isLoggedIn ? (
        <div className="account-head">
          {/* 사진 대신 닉네임 첫 글자 */}
          <span className="avatar" aria-hidden="true">
            {user.nickname[0]}
          </span>
          <div>
            <p>
              <strong>{user.nickname}</strong> 님
            </p>
            {/* 가입일 (한국 시간 기준) */}
            {user.joinedOn && <p className="small muted">가입일 {user.joinedOn}</p>}
          </div>
        </div>
      ) : (
        <p>로그인하면 관심 업종과 관심 종목을 저장할 수 있어요</p>
      )}

      {isLoggedIn ? (
        <>
          <ul className="list">
            <li>
              <button type="button" className="list-row" onClick={() => setModal({ type: 'password' })}>
                <span className="list-title">비밀번호 변경</span>
                <IconChevron />
              </button>
            </li>
            <li>
              <button type="button" className="list-row" onClick={openSector}>
                <span className="list-title">관심 업종 변경</span>
                <IconChevron />
              </button>
            </li>
          </ul>
          <div className="actions">
            <button type="button" onClick={handleLogout} disabled={busy}>
              로그아웃
            </button>
            <button type="button" className="danger" onClick={() => setModal({ type: 'withdraw' })}>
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
      {modal?.type === 'withdraw' && <WithdrawModal onClose={close} onDone={handleWithdrawn} />}
      {modal?.type === 'password' && (
        <ChangePasswordModal
          onClose={close}
          onDone={() => {
            close()
            showToast('비밀번호를 바꿨어요')
          }}
        />
      )}
      {modal?.type === 'sector' && (
        <SectorPickModal
          current={modal.current}
          onClose={close}
          onDone={() => {
            close()
            sectorChosen()
            showToast('관심 업종을 바꿨어요')
          }}
        />
      )}
    </section>
  )
}
