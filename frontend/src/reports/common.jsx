// 리포트 화면 공통: 날짜·값 표시, 원문 주소, 머리글, 요약 (홈 카드, 상세 화면, 산업군 화면)
import { Link } from 'react-router-dom'

// 흐름을 보여 주는 기간: 응답 값의 이름 끝부분과 표시 이름
export const PERIODS = [
  ['1m', '1개월'],
  ['3m', '3개월'],
  ['6m', '6개월'],
]

// 'YYYY-MM-DD' → 'M월 D일'
export function shortDate(iso) {
  const [, m, d] = iso.split('-').map(Number)
  return `${m}월 ${d}일`
}

// 리포트 날짜는 한국 시간 기준. 'sv-SE' 형식이 YYYY-MM-DD
export const todayKst = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' })

// +1.23% / -3.45%p / 값 없음은 "-". 저장된 값이 소수 2자리라 그대로 표시해 제목, 요약의 숫자와 같게 함
export const signed = (x, unit, digits = 2) => (x == null ? '-' : `${x > 0 ? '+' : ''}${x.toFixed(digits)}${unit}`)

// 등락률과 시장 대비 차이: 부호와 함께 오르면 빨강, 내리면 파랑. 0과 값 없음은 글자색 그대로
// - 색은 화면에 보이는 자릿수로 반올림한 값 기준. 0.00%에 색이 붙지 않게 함
export function Change({ value, unit, digits = 2 }) {
  const shown = Number((value ?? 0).toFixed(digits))
  const tone = shown > 0 ? ' is-up' : shown < 0 ? ' is-down' : ''
  return <span className={`change${tone}`}>{signed(value, unit, digits)}</span>
}

// 문장 속의 부호 있는 비율(+1.23%, -0.45%p)에 같은 색을 입힘. 부호가 없는 비율과 '10-20%' 같은 범위는 그대로
export function SignedText({ children: text }) {
  return text.split(/((?<![\d.%])[+-]\d[\d,]*(?:\.\d+)?%p?)/).map((part, i) => {
    if (i % 2 === 0) return part
    const isZero = !/[1-9]/.test(part)
    return (
      <span key={i} className={isZero ? 'change' : part[0] === '+' ? 'change is-up' : 'change is-down'}>
        {part}
      </span>
    )
  })
}

// 공시 원문 주소와 접수일(앞 8자리)은 접수번호로 만듦 (docs/spec/technical_spec.md 7-2). 번호 형식이 아니면 null
const isReceipt = (no) => /^\d{14}$/.test(no ?? '')
export const dartUrl = (no) => (isReceipt(no) ? `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${no}` : null)
export const receiptDate = (no) => (isReceipt(no) ? `${no.slice(0, 4)}-${no.slice(4, 6)}-${no.slice(6, 8)}` : null)

// 감사 위험 회사의 사유 목록. 항목은 pipeline/process/sector_rules.py의 audit_risk 값
export const auditReasons = (item) => [
  ...item.opinions.map((o) => `감사의견 ${o}`),
  ...(item.going_concern ? ['계속기업 불확실성'] : []),
]

// 상장 위험 회사의 사유와 단계. 항목은 pipeline/process/listing_risk.py의 값
export const listingReasons = (item) => item.reasons.map((r) => r.stage)
export const NOT_TRADED = '시세 기준일에 거래 없음'

// 판단에 쓴 재무 자료의 기간과 시점. 분기·반기보고서를 쓰기 전에 만든 리포트에는 사업연도만 있음
export const profitPeriod = (item) => item.period ?? `${item.fiscal_year}년`
// 실적 전환 회사 옆에 붙이는 표시. 판단은 그대로이고, 앞 보고서와 손익 분류가 달라져 흑자와 적자가 바뀐 회사
export const RECLASSIFIED = '손익 재분류 영향'
export const balanceDate = (item) => item.balance_date ?? `${item.fiscal_year}년`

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
      <span>시세 기준 {report.kind === 'stock' ? report.base_date : shortDate(report.base_date)}</span>
      {report.kind !== 'stock' && report.report_date !== todayKst() && <span className="tag">지난 리포트</span>}
    </p>
  )
}

export function Summary({ lines }) {
  return (
    <ul className="report-summary">
      {lines.map((line, i) => (
        <li key={i}><SignedText>{line}</SignedText></li>
      ))}
    </ul>
  )
}

// 화면 읽기 프로그램에서 리포트마다 버튼을 구분하도록 리포트 이름을 함께 읽음
export function DetailLink({ report, name, className }) {
  return (
    <Link to={`/reports/${report.report_id}`} className={`button ${className}`}>
      <span className="visually-hidden">{name}</span> 자세히 보기
    </Link>
  )
}

// 산업군의 최근 1·3·6개월 수익률과 시장 대비 차이
export function TrendTable({ trend }) {
  return (
    <table className="table">
      <caption className="visually-hidden">{trend.sector_name}의 최근 수익률과 시장 대비 차이</caption>
      <thead>
        <tr>
          <th scope="col">기간</th>
          <th scope="col">수익률</th>
          <th scope="col">시장 대비</th>
        </tr>
      </thead>
      <tbody>
        {PERIODS.map(([key, label]) => (
          <tr key={key}>
            <th scope="row">최근 {label}</th>
            <td><Change value={trend[`return_${key}`]} unit="%" /></td>
            <td><Change value={trend[`excess_${key}`]} unit="%p" /></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
