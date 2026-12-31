// 로그인한 회원의 계정 기능 (ACC-02, ACC-03): 비밀번호 변경, 관심 업종 변경, 로그아웃, 회원탈퇴
// - 헤더의 설정 메뉴(SettingsMenu)와 계정 화면(AccountPage)이 함께 사용
// - modals를 화면에 넣어야 모달이 열림. 헤더 안에 넣으면 배경 흐림(backdrop-filter) 때문에 화면 전체를 덮지 못하므로 헤더 밖에 넣음
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import SectorPickModal from '../news/SectorPickModal.jsx'
import { useToast } from '../toast.jsx'
import ChangePasswordModal from './ChangePasswordModal.jsx'
import WithdrawModal from './WithdrawModal.jsx'

export default function useAccountActions() {
  const { sectorChosen, logOut } = useAuth()
  const { showToast } = useToast()
  const navigate = useNavigate()
  const [modal, setModal] = useState(null) // 열린 모달 하나: { type: 'password' | 'sector' | 'withdraw', ... }
  const [busy, setBusy] = useState(false)

  const close = () => setModal(null)

  function finish(message) {
    close()
    showToast(message)
  }

  // 지금 선택한 업종을 표시한 채 SectorPickModal 열기
  async function changeSector() {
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

  const modals = (
    <>
      {modal?.type === 'password' && <ChangePasswordModal onClose={close} onDone={() => finish('비밀번호를 바꿨어요')} />}
      {modal?.type === 'sector' && (
        <SectorPickModal
          current={modal.current}
          onClose={close}
          onDone={() => {
            sectorChosen()
            finish('관심 업종을 바꿨어요')
          }}
        />
      )}
      {modal?.type === 'withdraw' && (
        <WithdrawModal
          onClose={close}
          onDone={() => {
            logOut()
            navigate('/home')
            finish('탈퇴했어요. 그동안 함께해 주셔서 고마워요')
          }}
        />
      )}
    </>
  )

  return {
    busy,
    changePassword: () => setModal({ type: 'password' }),
    changeSector,
    logOut: handleLogout,
    withdraw: () => setModal({ type: 'withdraw' }),
    modals,
  }
}
