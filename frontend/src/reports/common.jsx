// 리포트 화면 공통: 날짜·값 표시, 원문 주소, 머리글, 요약 (홈 카드와 상세 화면)
import GlossaryText from '../components/GlossaryText.jsx'

// 'YYYY-MM-DD' → 'M월 D일'
export function shortDate(iso) {
  const [, m, d] = iso.split('-').map(Number)
  return `${m}월 ${d}일`
}

// 리포트 날짜는 한국 시간 기준. 'sv-SE' 형식이 YYYY-MM-DD
const todayKst = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' })

// +1.2% / -3.4%p / 값 없음은 "-"
export const signed = (x, unit, digits = 1) => (x == null ? '-' : `${x > 0 ? '+' : ''}${x.toFixed(digits)}${unit}`)

// 공시 원문 주소와 접수일(앞 8자리)은 접수번호로 만듦 (docs/technical_spec.md 7-2). 번호 형식이 아니면 null
const isReceipt = (no) => /^\d{14}$/.test(no ?? '')
export const dartUrl = (no) => (isReceipt(no) ? `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${no}` : null)
export const receiptDate = (no) => (isReceipt(no) ? `${no.slice(0, 4)}-${no.slice(4, 6)}-${no.slice(6, 8)}` : null)

// 새 창으로 여는 원문 링크. 웹 주소가 아니면 글자만 표시
export function SourceLink({ url, children }) {
  if (!/^https?:\/\//.test(url ?? '')) return <span>{children}</span>
  return (
    <a href={url} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  )
}

export function ReportMeta({ name, report }) {
  return (
    <p className="meta">
      <span>{name}</span>
      <span>{shortDate(report.report_date)}</span>
      <span>시세 기준 {shortDate(report.base_date)}</span>
      {report.report_date !== todayKst() && <span className="tag">지난 리포트</span>}
    </p>
  )
}

export function Summary({ lines }) {
  return (
    <ul className="report-summary">
      {lines.map((line, i) => (
        <li key={i}>
          <GlossaryText text={line} />
        </li>
      ))}
    </ul>
  )
}
