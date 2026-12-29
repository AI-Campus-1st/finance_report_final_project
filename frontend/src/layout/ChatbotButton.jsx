// SCR-00-E07·CMP-01-E01 플로팅 챗봇 버튼
// - 로그인: 버튼으로 챗봇 창(ChatPanel) 열기. 창이 열려 있는 동안 버튼은 숨기고, 창의 [닫기]나 Esc로 닫으면 버튼을 다시 표시하며 포커스 복귀
//   창은 닫아도 지우지 않고 숨겨서 대화 유지. 사용자가 바뀌면 key로 새 창(대화 초기화)
// - 열림 상태와 질문 중인 리포트는 chat/chatContext.jsx. 이 버튼으로 열면 리포트 없이 시작
// - [챗봇에게 질문하기]로 열었으면 닫을 때 그 버튼으로 포커스 복귀
// - 비로그인: 잠금 아이콘. 누르면 "로그인하면 쓸 수 있어요" + [로그인] [가입] (챗봇 창은 열지 않음)
import { useEffect, useRef } from 'react'
import { flushSync } from 'react-dom'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth.jsx'
import ChatPanel from '../chat/ChatPanel.jsx'
import { useChat } from '../chat/chatContext.jsx'
import { IconChat, IconClose, IconLock } from '../components/icons.jsx'

export default function ChatbotButton() {
  const { isLoggedIn, user } = useAuth()
  const { open, report, openerRef, openGeneral, close: closeChat } = useChat()
  const fabRef = useRef(null)
  const loginRef = useRef(null)
  const locked = !isLoggedIn && open

  // 카드의 버튼은 잠금 안내와 떨어져 있으므로 안내가 열리면 [로그인]으로 포커스 이동
  useEffect(() => {
    if (locked && report) loginRef.current?.focus()
  }, [locked, report])

  // 숨긴 버튼에는 포커스를 줄 수 없으므로 flushSync로 버튼을 화면에 먼저 다시 표시한 뒤 포커스 이동
  function close() {
    flushSync(closeChat)
    const opener = openerRef.current?.isConnected ? openerRef.current : fabRef.current
    opener?.focus()
  }

  return (
    <>
      {isLoggedIn && <ChatPanel key={user.nickname} open={open} onClose={close} />}
      {locked && (
        <div className="chat-lock" role="dialog" aria-label="챗봇 잠금 안내" onKeyDown={(e) => e.key === 'Escape' && close()}>
          <p>로그인하면 쓸 수 있어요</p>
          <div className="actions">
            <Link ref={loginRef} to="/account?auth=login" className="button primary small-button" onClick={closeChat}>
              로그인
            </Link>
            <Link to="/account?auth=signup" className="button small-button" onClick={closeChat}>
              가입
            </Link>
          </div>
        </div>
      )}
      <button
        ref={fabRef}
        type="button"
        className="chat-fab"
        hidden={isLoggedIn && open}
        onClick={open ? close : openGeneral}
        aria-expanded={open}
        aria-label={open ? '챗봇 닫기' : '챗봇 열기'}
      >
        {open ? <IconClose /> : <IconChat />}
        {!isLoggedIn && (
          <span className="chat-fab-lock">
            <IconLock />
          </span>
        )}
      </button>
    </>
  )
}
