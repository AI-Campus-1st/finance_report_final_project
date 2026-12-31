// 헤더의 설정 메뉴 (COM-01): 톱니바퀴 버튼 아래에 계정 기능을 펼침
// - 마우스: 올리면 열리고 벗어나면 닫힘. 누르면 열린 채로 유지
// - 터치, 키보드: 버튼을 누르면 열리고 다시 누르면 닫힘. 바깥을 누르거나 Esc, 초점이 벗어나면 닫힘
// - 비로그인이면 [로그인], [가입] 표시
// - actions: useAccountActions의 결과. 모달은 AppLayout이 헤더 밖에 표시
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import AccountHead from '../account/AccountHead.jsx'
import { useAuth } from '../auth.jsx'
import { IconSettings } from '../components/icons.jsx'

const CLOSE_DELAY = 200 // 버튼과 메뉴 사이를 비스듬히 지나도 닫히지 않게 두는 시간(ms)

export default function SettingsMenu({ actions }) {
  const { user, isLoggedIn } = useAuth()
  const [open, setOpen] = useState(false)
  const boxRef = useRef(null)
  const buttonRef = useRef(null)
  const pointerRef = useRef('') // 마지막으로 누른 방법: 'mouse' | 'touch' | 'pen'
  const timerRef = useRef(0)

  useEffect(() => () => clearTimeout(timerRef.current), [])

  useEffect(() => {
    if (!open) return undefined
    function onPointerDown(e) {
      if (!boxRef.current.contains(e.target)) setOpen(false)
    }
    function onKey(e) {
      if (e.key !== 'Escape') return
      if (boxRef.current.contains(document.activeElement)) buttonRef.current.focus()
      setOpen(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    window.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      window.removeEventListener('keydown', onKey)
    }
  }, [open])

  function handleEnter(e) {
    if (e.pointerType !== 'mouse') return
    clearTimeout(timerRef.current)
    setOpen(true)
  }

  function handleLeave(e) {
    if (e.pointerType !== 'mouse') return
    timerRef.current = setTimeout(() => setOpen(false), CLOSE_DELAY)
  }

  // 마우스는 올릴 때 이미 열려 있어, 눌렀을 때 닫히지 않게 함. 키보드로 누르면 detail이 0
  function handleClick(e) {
    const byMouse = e.detail > 0 && pointerRef.current === 'mouse'
    setOpen((now) => byMouse || !now)
  }

  // 메뉴가 닫히면 누른 항목이 사라지므로, 모달을 닫은 뒤 초점이 돌아올 톱니바퀴 버튼으로 먼저 옮김
  function choose(action) {
    buttonRef.current.focus()
    setOpen(false)
    action?.()
  }

  return (
    <div
      ref={boxRef}
      className="settings"
      onPointerEnter={handleEnter}
      onPointerLeave={handleLeave}
      onBlur={(e) => e.relatedTarget && !boxRef.current.contains(e.relatedTarget) && setOpen(false)}
    >
      <button
        ref={buttonRef}
        type="button"
        className="icon-button"
        aria-label="설정"
        aria-expanded={open}
        aria-controls="settings-menu"
        onPointerDown={(e) => {
          pointerRef.current = e.pointerType
        }}
        onClick={handleClick}
      >
        <IconSettings />
      </button>
      <div id="settings-menu" className="settings-menu" hidden={!open}>
        {isLoggedIn ? (
          <>
            <AccountHead user={user} />
            <ul>
              <li>
                <button type="button" onClick={() => choose(actions.changePassword)}>
                  비밀번호 변경
                </button>
              </li>
              <li>
                <button type="button" onClick={() => choose(actions.changeSector)}>
                  관심 업종 변경
                </button>
              </li>
              <li>
                <button type="button" onClick={() => choose(actions.logOut)} disabled={actions.busy}>
                  로그아웃
                </button>
              </li>
              <li>
                <button type="button" className="is-danger" onClick={() => choose(actions.withdraw)}>
                  회원탈퇴
                </button>
              </li>
            </ul>
          </>
        ) : (
          <>
            <p className="small muted">로그인하면 관심 업종과 관심 종목을 저장할 수 있어요</p>
            <ul>
              <li>
                <Link to="/account?auth=login" onClick={() => choose()}>
                  로그인
                </Link>
              </li>
              <li>
                <Link to="/account?auth=signup" onClick={() => choose()}>
                  가입
                </Link>
              </li>
            </ul>
          </>
        )}
      </div>
    </div>
  )
}
