// [챗봇에게 질문하기]: 이 리포트를 기준으로 챗봇 창 열기. 비로그인이면 챗봇 잠금 안내가 열림 (ChatbotButton)
// - 창에 표시할 이름: 오늘의 리포트, 산업군 이름, 종목 이름(산업군 이름이 없는 종목 리포트)
import { useChat } from '../chat/chatContext.jsx'

export default function AskButton({ report, className = '' }) {
  const { openReport } = useChat()
  const title = report.kind === 'market' ? '오늘의 리포트' : `${report.sector_name ?? report.body.stock_name} 리포트`
  const { report_id, suggested_questions } = report
  return (
    <button
      type="button"
      className={`block-mobile ${className}`}
      onClick={(e) => openReport({ report_id, title, suggested_questions }, e.currentTarget)}
    >
      <span className="visually-hidden">{title}</span> 챗봇에게 질문하기
    </button>
  )
}
