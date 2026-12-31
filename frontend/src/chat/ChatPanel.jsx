// 챗봇 창 (CHT-01, docs/spec/functions.md 4-3)
// - 머리글("챗봇에게 질문하기", 휴지통 아이콘(대화 지우기), [닫기])과 안내, 검색 범위 안내
//   대화 지우기: 대화가 있을 때만 표시. 한 번 더 확인한 뒤 서버와 화면의 대화를 모두 삭제. 질문 중인 리포트와 남은 질문 수는 유지
//   크기 조절: 머리글을 위아래로 끌면 높이, 왼쪽 가장자리를 끌면 폭, 왼쪽 위 모서리를 끌면 둘 다. 머리글은 항상 보임
// - 질문 중인 리포트(CHT-04): 이름과 [끄기]. 질문마다 그때의 리포트를 기억해 [다시 시도]도 같은 리포트로 요청
//   리포트를 찾을 수 없으면(REPORT_NOT_FOUND) 오류를 표시하고 리포트를 끔. 그 질문의 [다시 시도]는 리포트 없이 요청
// - 추천 질문: 대화가 비어 있을 때만. 리포트가 있으면(CHT-06) 대화 아래에 그 리포트의 질문 중 아직 묻지 않은 것
// - 대화 영역: 질문 → 답변(ChatAnswer). 처음 열 때 GET /api/chat/history로 이전 대화 복원
// - 입력창(500자, 아래에 공백 포함 글자 수 N/500), 오늘 남은 질문 N회 (답변 응답의 remaining_today. 첫 답변 전에는 알 수 없어 표시하지 않음)
// - 오류: LLM 실패·기타 오류는 해당 질문에만 안내 + [다시 시도], 하루 한도(429 RATE_LIMITED)는 입력창 비활성
// - 근거 없음 답변이 마지막 답변이면 [일반 정보 찾아보기] 버튼 → 같은 질문을 웹 검색으로 다시 요청 (CHT-02)
// - 창을 닫아도 대화를 유지하도록 ChatbotButton이 이 컴포넌트를 지우지 않고 숨김(hidden)
import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { IconClose, IconTrash } from '../components/icons.jsx'
import usePanelResize from '../hooks/usePanelResize.js'
import ChatAnswer from './ChatAnswer.jsx'
import { useChat } from './chatContext.jsx'

const MAX_CHARS = 500
const MIN_OPEN_HEIGHT = 240 // 이보다 낮게 줄인 채 닫았으면 다시 열 때 기본 높이로 표시 (px)
const KEY_STEP = 40 // 화살표 키 1번에 바뀌는 크기 (px)
const SUGGESTIONS = ['오늘 시장 어땠어?', '최근 1개월 가장 강했던 산업군은 어디야?', '반도체 산업 요즘 어때?']

let nextId = 1

export default function ChatPanel({ open, onClose }) {
  const { report, draftRef, clearReport } = useChat()
  const reportId = report?.report_id ?? null
  // 메시지 하나: { id, question, web(웹 검색 요청 여부), reportId(질문 기준 리포트), status: 'pending' | 'done' | 'failed', turn(답변), error }
  const [messages, setMessages] = useState([])
  const [loaded, setLoaded] = useState(false)
  const [remaining, setRemaining] = useState(null)
  const [text, setText] = useState('')
  const [clearStep, setClearStep] = useState(null) // 대화 지우기: null | 'confirm' | 'clearing' | 'failed'
  const panelRef = useRef(null)
  const inputRef = useRef(null)
  const clearRef = useRef(null)
  const closeRef = useRef(null)
  const endRef = useRef(null)
  const lastTurnRef = useRef(null)
  const answeredId = useRef(null) // 방금 답변이 온 메시지
  const { size, setSize, dragProps, stepBy } = usePanelResize(panelRef)

  // 처음 열 때 한 번만 이전 대화 복원. 실패하면 빈 대화로 시작
  useEffect(() => {
    if (!open || loaded) return
    let alive = true
    api
      .chatHistory()
      .then((turns) => {
        if (!alive) return
        // 웹 검색 답변(answer_type 'web')은 웹 검색 요청에만 저장되므로, 질문 앞 "일반 정보 찾아보기:" 표시도 함께 복원
        setMessages(
          turns.map((t) => ({ id: nextId++, question: t.question, web: t.answer_type === 'web', status: 'done', turn: t })),
        )
      })
      .catch(() => {})
      .finally(() => alive && setLoaded(true))
    return () => {
      alive = false
    }
  }, [open, loaded])

  // 열릴 때 입력창에 포커스. 머리글만 남긴 채 닫았으면 높이를 기본으로 되돌림
  useEffect(() => {
    if (!open) return
    setSize((s) => (s.h !== null && s.h < MIN_OPEN_HEIGHT ? { ...s, h: null } : s))
    inputRef.current?.focus()
  }, [open, reportId, setSize])

  // 새 메시지가 생기거나 리포트가 바뀌면 맨 아래로 스크롤
  // 방금 온 답변이 길어 처음이 가려지면 질문부터 보이게 함
  useEffect(() => {
    if (!open || !endRef.current) return
    endRef.current.scrollIntoView({ block: 'end' })
    const turn = lastTurnRef.current
    if (turn && answeredId.current === messages.at(-1)?.id
        && turn.getBoundingClientRect().top < turn.parentElement.getBoundingClientRect().top) {
      turn.scrollIntoView({ block: 'start' })
    }
    answeredId.current = null
  }, [messages, open, reportId])

  const update = (id, patch) => setMessages((list) => list.map((m) => (m.id === id ? { ...m, ...patch } : m)))

  // 새 질문은 지금 리포트를 기준으로 보냄. 웹 검색은 리포트를 쓰지 않음
  function ask(question, web = false) {
    const message = { id: nextId++, question, web, reportId: web ? null : reportId, status: 'pending' }
    setMessages((list) => [...list, message])
    send(message)
  }

  function retry(message) {
    update(message.id, { status: 'pending', error: null })
    send(message)
  }

  async function send({ id, question, web, reportId: askedReport }) {
    try {
      const turn = await api.chatAsk(question, { webSearch: web, reportId: askedReport })
      answeredId.current = id
      update(id, { status: 'done', turn })
      setRemaining(turn.remaining_today)
    } catch (e) {
      if (e.code === 'RATE_LIMITED') {
        // 한도 초과: 질문을 대화에서 빼고 입력창 비활성
        setMessages((list) => list.filter((m) => m.id !== id))
        setRemaining(0)
        return
      }
      if (e.code === 'REPORT_NOT_FOUND') {
        update(id, { status: 'failed', error: '리포트를 찾을 수 없어요. 다시 시도하면 리포트 없이 답해요', reportId: null })
        clearReport(askedReport)
        return
      }
      const error = e.code === 'LLM_UNAVAILABLE' ? '답변을 만들지 못했어요' : e.message
      update(id, { status: 'failed', error })
    }
  }

  function submit(e) {
    e.preventDefault()
    const question = text.trim()
    if (!question) return
    setText('')
    ask(question)
  }

  async function clearChat() {
    setClearStep('clearing')
    try {
      await api.clearChatHistory()
      setMessages([])
      setClearStep(null)
      // 질문 횟수를 다 쓰면 입력창에 포커스를 줄 수 없어 [닫기]로 이동
      ;(exhausted ? closeRef : inputRef).current?.focus()
    } catch {
      setClearStep('failed')
    }
  }

  function cancelClear() {
    setClearStep(null)
    clearRef.current?.focus()
  }

  function close() {
    if (clearStep !== 'clearing') setClearStep(null)
    onClose()
  }

  // Esc: 대화 지우기를 확인하는 중이면 확인만 취소
  function onKeyDown(e) {
    if (e.key !== 'Escape') return
    if (clearStep === 'confirm' || clearStep === 'failed') cancelClear()
    else close()
  }

  // 답변을 기다리거나 대화를 지우는 동안에는 새 질문과 대화 지우기를 막음
  const busy = clearStep === 'clearing' || messages.some((m) => m.status === 'pending')
  const exhausted = remaining === 0
  // 새로고침하면 사라지는 내용: 쓰던 질문, 기다리는 답변, [다시 시도]를 누를 수 있는 질문
  const hasDraft = busy || text !== '' || messages.some((m) => m.status === 'failed')
  useEffect(() => {
    draftRef.current = hasDraft
    return () => {
      draftRef.current = false
    }
  }, [draftRef, hasDraft])
  // 대화가 있으면 리포트의 추천 질문만 표시. 이 리포트에 이미 한 질문은 제외
  const asked = new Set(messages.filter((m) => m.reportId === reportId).map((m) => m.question))
  const suggestions = report ? report.suggested_questions.filter((q) => !asked.has(q)) : messages.length === 0 ? SUGGESTIONS : []
  // 서버는 마지막 답변이 같은 질문의 근거 없음일 때만 웹 검색을 받으므로 마지막 메시지에만 버튼
  const lastId = messages.at(-1)?.id

  // 끌어서 바꾼 크기를 CSS 변수로 전달. 바꾸지 않았으면 CSS 기본값 사용
  const sizeVars = {
    ...(size.w !== null && { '--chat-w': `${size.w}px` }),
    ...(size.h !== null && { '--chat-h': `${size.h}px` }),
  }
  function resizeByKey(e, dirs) {
    const step = dirs[e.key]
    if (!step) return
    e.preventDefault() // 화살표 키로 화면이 스크롤되지 않게 함
    stepBy(...step)
  }

  return (
    <section
      ref={panelRef}
      className={`chat-panel${size.h !== null ? ' is-resized' : ''}`}
      style={sizeVars}
      role="dialog"
      aria-label="챗봇에게 질문하기"
      hidden={!open}
      onKeyDown={onKeyDown}
    >
      <header className="chat-head" {...dragProps(false, true)}>
        <span
          className="chat-grip"
          role="separator"
          aria-orientation="horizontal"
          aria-label="챗봇 창 높이 조절"
          aria-valuenow={Math.round(size.h ?? window.innerHeight)}
          tabIndex={0}
          onKeyDown={(e) => resizeByKey(e, { ArrowUp: [0, KEY_STEP], ArrowDown: [0, -KEY_STEP] })}
        />
        <strong>챗봇에게 질문하기</strong>
        {messages.length > 0 && (
          <button
            ref={clearRef}
            type="button"
            className="icon-button"
            onClick={() => setClearStep('confirm')}
            disabled={busy}
            aria-label="대화 지우기"
            title="대화 지우기"
          >
            <IconTrash />
          </button>
        )}
        <button ref={closeRef} type="button" className="icon-button" onClick={close} aria-label="챗봇 닫기">
          <IconClose />
        </button>
      </header>
      {clearStep && (
        <div className="chat-clear small" role="group" aria-label="대화 지우기 확인">
          <p role={clearStep === 'failed' ? 'alert' : undefined}>
            {clearStep === 'failed' ? '대화를 지우지 못했어요. 다시 시도해 주세요' : '대화를 모두 지울까요? 되돌릴 수 없어요'}
          </p>
          <div className="actions">
            <button type="button" className="small-button" onClick={cancelClear} disabled={clearStep === 'clearing'} autoFocus>
              취소
            </button>
            <button type="button" className="danger small-button" onClick={clearChat} disabled={busy}>
              지우기
            </button>
          </div>
        </div>
      )}
      <span
        className="chat-resize-x"
        role="separator"
        aria-orientation="vertical"
        aria-label="챗봇 창 폭 조절"
        aria-valuenow={Math.round(size.w ?? 480)}
        tabIndex={0}
        onKeyDown={(e) => resizeByKey(e, { ArrowLeft: [KEY_STEP, 0], ArrowRight: [-KEY_STEP, 0] })}
        {...dragProps(true, false)}
      />
      <span className="chat-resize-xy" aria-hidden="true" {...dragProps(true, true)} />
      <p className="chat-guide small muted">
        매매 권유 없이 리포트와 공식 문서를 근거로 답해요
        <br />
        분석 리포트, 공시, 보도자료, 용어 사전에서 찾아요
      </p>

      {report && (
        <div className="chat-report small">
          <span>
            <strong>{report.title}</strong> 기준으로 질문 중
          </span>
          <button type="button" className="link" onClick={() => clearReport()} aria-label="리포트 기준 끄기">
            끄기
          </button>
        </div>
      )}

      <div className="chat-body" aria-live="polite">
        {messages.map((m) => (
          <div key={m.id} className="chat-turn" ref={m.id === lastId ? lastTurnRef : null}>
            <p className="chat-bubble chat-bubble-question">{m.web ? `일반 정보 찾아보기: ${m.question}` : m.question}</p>
            {m.status === 'pending' && (
              <p className="muted small">{m.web ? '웹에서 찾고 있어요' : '자료를 찾고 있어요'}</p>
            )}
            {m.status === 'done' && (
              <ChatAnswer
                turn={m.turn}
                onNavigate={close}
                onWebSearch={m.id === lastId && !busy && !exhausted ? () => ask(m.question, true) : null}
              />
            )}
            {m.status === 'failed' && (
              <div className="notice warn small chat-failed" role="alert">
                <span>{m.error}</span>
                <button type="button" className="small-button" onClick={() => retry(m)}>
                  다시 시도
                </button>
              </div>
            )}
          </div>
        ))}
        {loaded && !busy && suggestions.length > 0 && (
          <div className="chips chat-suggestions" role="group" aria-label="추천 질문">
            {suggestions.map((q) => (
              <button key={q} type="button" disabled={exhausted} onClick={() => ask(q)}>
                {q}
              </button>
            ))}
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form className="chat-input" onSubmit={submit}>
        {exhausted && <p className="small muted">오늘 질문 횟수를 모두 사용했어요</p>}
        {!exhausted && remaining !== null && <p className="small muted">오늘 남은 질문 {remaining}회</p>}
        <div className="chat-input-row">
          <input
            ref={inputRef}
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={MAX_CHARS}
            placeholder="개인 정보는 입력하지 마세요"
            aria-label="질문 입력"
            disabled={exhausted}
          />
          <button type="submit" className="primary" disabled={exhausted || busy || !text.trim()}>
            보내기
          </button>
        </div>
        {/* 공백 포함 글자 수. 입력창 maxLength로 500자를 넘길 수 없고, 서버는 앞뒤 공백을 지운 뒤 500자 이하인지 확인 */}
        <p className={`small chat-count ${text.length >= MAX_CHARS ? 'is-full' : 'muted'}`} aria-live="polite">
          {text.length}/{MAX_CHARS}
        </p>
      </form>
    </section>
  )
}
