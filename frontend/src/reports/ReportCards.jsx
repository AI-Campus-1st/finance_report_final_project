// 홈 리포트 카드 (HOM-01·HOM-02, docs/spec/functions.md 4-1). GET /api/reports/today
// - 오늘의 리포트: 와인색 강조 영역(화면에 1개). 비로그인 포함 누구나
// - 관심 업종: 로그인 사용자만. 리포트가 없는 산업군이면 최근 1·3·6개월 흐름 표시
// - 오늘 만든 리포트가 아니면(일·월요일, 휴장일, 그날 생성 전, 생성 실패) "지난 리포트" 표시
// - 시장 리포트가 없으면 "오늘의 리포트를 준비 중이에요", 불러오기 실패는 카드 자리에 [다시 시도]
// - 로그인 상태가 바뀌거나 관심 업종을 바꾸면(SECTOR_EVENT) 다시 조회
// - [자세히 보기]는 리포트 상세 화면(/reports/:id)으로 이동, [챗봇에게 질문하기]는 그 리포트로 챗봇 창 열기
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import { SECTOR_EVENT } from '../news/SectorPickModal.jsx'
import AskButton from './AskButton.jsx'
import { DetailLink, ReportMeta, Summary, TrendTable, shortDate } from './common.jsx'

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

function MarketCard({ report }) {
  return (
    <article className="hero">
      <div className="hero-text">
        <ReportMeta name="오늘의 리포트" report={report} />
        <h2 className="hero-title">{report.headline}</h2>
        <Summary lines={report.summary} />
      </div>
      <div className="hero-actions">
        <DetailLink report={report} name="오늘의 리포트" className="primary block-mobile" />
        <AskButton report={report} className="on-wine" />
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
      <div className="actions">
        <DetailLink report={report} name={`${report.sector_name} 리포트`} className="soft block-mobile" />
        <AskButton report={report} />
      </div>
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
      <TrendTable trend={trend} />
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
