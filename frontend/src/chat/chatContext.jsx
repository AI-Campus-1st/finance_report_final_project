// 챗봇 창의 열림 상태와 질문 중인 리포트 공유 (React Context, CHT-04)
// - 카드와 상세 화면의 [챗봇에게 질문하기]: openReport로 리포트를 바꾸고 창 열기
// - 오른쪽 아래 버튼: openGeneral로 리포트를 비우고 창 열기. 이때 서버는 최신 시장·산업군 리포트를 먼저 사용
// - 창을 닫아도 리포트는 그대로 두지만, 다시 여는 두 방법 모두 리포트를 새로 정하므로 이전 리포트가 남지 않음
// - draftRef.current: 쓰던 질문이나 기다리는 답변이 있는지. 창을 닫아도 남아 있으며, 새 버전으로 새로고침하기 전에 확인
// - 사용자가 바뀌면(로그인, 로그아웃) 리포트를 비움
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../auth.jsx'

const ChatContext = createContext(null)

export function ChatProvider({ children }) {
  const { user } = useAuth()
  const nickname = user?.nickname ?? null
  const [open, setOpen] = useState(false)
  const [report, setReport] = useState(null) // { report_id, title, suggested_questions }
  const openerRef = useRef(null) // 창을 연 [챗봇에게 질문하기] 버튼. 닫을 때 포커스 복귀
  const draftRef = useRef(false)

  useEffect(() => setReport(null), [nickname])

  const openReport = useCallback((next, opener) => {
    openerRef.current = opener
    setReport(next)
    setOpen(true)
  }, [])
  const openGeneral = useCallback(() => {
    openerRef.current = null
    setReport(null)
    setOpen(true)
  }, [])
  const close = useCallback(() => setOpen(false), [])
  // id를 주면 그 리포트일 때만 비움 (답변을 기다리는 사이 다른 리포트로 바꾼 경우 유지)
  const clearReport = useCallback((id) => setReport((r) => (id === undefined || r?.report_id === id ? null : r)), [])

  const value = useMemo(
    () => ({ open, report, openerRef, draftRef, openReport, openGeneral, close, clearReport }),
    [open, report, openReport, openGeneral, close, clearReport],
  )
  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>
}

export function useChat() {
  return useContext(ChatContext)
}
