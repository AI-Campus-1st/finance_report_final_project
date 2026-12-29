// 홈 리포트 카드 (HOM-01·HOM-02, docs/functions.md 4-1). GET /api/reports/today
// - 오늘의 리포트: 와인색 강조 영역(화면에 1개). 비로그인 포함 누구나
// - 관심 업종: 로그인 사용자만. 리포트가 없는 산업군이면 최근 1·3·6개월 흐름 표시
// - 오늘 만든 리포트가 아니면(일·월요일, 휴장일, 08:00 전, 생성 실패) "지난 리포트" 표시
// - 시장 리포트가 없으면 "오늘의 리포트를 준비 중이에요", 불러오기 실패는 카드 자리에 [다시 시도]
// - 로그인 상태가 바뀌거나 관심 업종을 바꾸면(SECTOR_EVENT) 다시 조회
// - TODO: [자세히 보기]는 리포트 상세 화면(#54), [챗봇에게 질문하기]는 챗봇 연결(#56)과 함께 추가
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import GlossaryText from '../components/GlossaryText.jsx'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import { SECTOR_EVENT } from '../news/SectorPickModal.jsx'

const PERIODS = [
  ['1m', '1개월'],
  ['3m', '3개월'],
  ['6m', '6개월'],
]

// 'YYYY-MM-DD' → 'M월 D일'
function shortDate(iso) {
  const [, m, d] = iso.split('-').map(Number)
  return `${m}월 ${d}일`
}

// 리포트 날짜는 한국 시간 기준. 'sv-SE' 형식이 YYYY-MM-DD
const todayKst = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' })

// +1.2% / -3.4%p / 값 없음은 "-"
const signed = (x, unit) => (x == null ? '-' : `${x > 0 ? '+' : ''}${x.toFixed(1)}${unit}`)

function useReportsToday(isLoggedIn) {
  const [state, setState] = useState({ loading: true, data: null, error: null })

  const reload = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: null }))
    api
      .reportsToday()
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((e) => setState({ loading: false, data: null, error: e.message }))
  }, [])

  useEffect(() => {
    reload()
    window.addEventListener(SECTOR_EVENT, reload)
    return () => window.removeEventListener(SECTOR_EVENT, reload)
  }, [reload, isLoggedIn])

  return { ...state, reload }
}

function ReportMeta({ name, report }) {
  return (
    <p className="meta">
      <span>{name}</span>
      <span>{shortDate(report.report_date)}</span>
      <span>시세 기준 {shortDate(report.base_date)}</span>
      {report.report_date !== todayKst() && <span className="tag">지난 리포트</span>}
    </p>
  )
}

function Summary({ lines }) {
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

function MarketCard({ report }) {
  return (
    <article className="hero">
      <div className="hero-text">
        <ReportMeta name="오늘의 리포트" report={report} />
        <h2 className="hero-title">{report.headline}</h2>
        <Summary lines={report.summary} />
      </div>
    </article>
  )
}

function SectorCard({ report }) {
  return (
    <article className="card">
      <ReportMeta name={`관심 업종 ${report.sector_name}`} report={report} />
      <h2 className="section-title">{report.headline}</h2>
      <Summary lines={report.summary} />
    </article>
  )
}

// 리포트를 제공하지 않는 산업군의 흐름. 값은 최신 시장 리포트에 저장된 것이라 시세 기준일도 같음
function TrendCard({ trend, baseDate }) {
  return (
    <article className="card">
      <p className="meta">
        <span>관심 업종</span>
        <span>시세 기준 {shortDate(baseDate)}</span>
      </p>
      <h2 className="section-title">{trend.sector_name}</h2>
      <p className="muted">이 산업군 리포트는 준비 중이에요</p>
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
              <td>{signed(trend[`return_${key}`], '%')}</td>
              <td>{signed(trend[`excess_${key}`], '%p')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </article>
  )
}

export default function ReportCards({ isLoggedIn }) {
  const { loading, data, error, reload } = useReportsToday(isLoggedIn)

  if (loading && !data) return <Loading lines={2} label="오늘의 리포트를 불러오는 중이에요" />
  if (error) return <ErrorState message={`오늘의 리포트를 불러오지 못했어요. ${error}`} onRetry={reload} />

  return (
    <>
      {data.market ? <MarketCard report={data.market} /> : <Empty title="오늘의 리포트를 준비 중이에요" />}
      {data.sector && <SectorCard report={data.sector} />}
      {data.sector_trend && <TrendCard trend={data.sector_trend} baseDate={data.market.base_date} />}
    </>
  )
}
