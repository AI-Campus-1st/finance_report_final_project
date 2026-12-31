// 회원탈퇴 확인 (ACC-02)
// - "탈퇴 내용을 확인했어요"를 체크해야 [탈퇴] 활성
// - 성공하면 onDone 호출 (로그아웃, 홈 탭 이동, 토스트는 useAccountActions에서 처리)
import { useState } from 'react'
import { api } from '../api.js'
import Modal from '../components/Modal.jsx'

export default function WithdrawModal({ onClose, onDone }) {
  const [agreed, setAgreed] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function withdraw() {
    setBusy(true)
    setError(null)
    try {
      await api.withdraw()
      onDone()
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <Modal title="회원탈퇴" onClose={onClose}>
      <p className="notice warn">탈퇴하면 계정과 관심 업종, 관심 종목, 챗봇 대화가 모두 삭제되며 되돌릴 수 없어요</p>

      <label className="toggle">
        <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
        탈퇴 내용을 확인했어요
      </label>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
      <div className="modal-actions">
        <button type="button" onClick={onClose} disabled={busy}>
          취소
        </button>
        <button type="button" className="danger" onClick={withdraw} disabled={!agreed || busy}>
          탈퇴
        </button>
      </div>
    </Modal>
  )
}
