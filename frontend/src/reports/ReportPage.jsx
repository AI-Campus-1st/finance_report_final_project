// 리포트 상세 (/reports/:id, RPT-01·RPT-02·RPT-03). GET /api/reports/{id}
// - 공통: 날짜, 제목, 요약, 분석 문장과 근거. 문장 작성에 실패해 기본 문장으로 저장된 리포트(data_only)도 같은 화면
// - 본문: 시장은 MarketSections, 산업군은 SectorSections. 예정된 일정(UpcomingEvents)은 모든 종류에 표시. 직전 리포트와 달라진 회사(Changes)는 시장과 산업군에 표시
// - 비로그인으로 산업군 리포트를 열면(401) 로그인 안내, 없는 리포트(404)는 홈으로 가는 안내
// - [챗봇에게 질문하기]는 이 리포트로 챗봇 창 열기
import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigationType, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import RequireLogin from '../pages/RequireLogin.jsx'
import AskButton from './AskButton.jsx'
import Changes from './Changes.jsx'
import ClaimList from './ClaimList.jsx'
import EvidenceList from './EvidenceList.jsx'
import MarketSections from './MarketSections.jsx'
import SectorSections, { WatchPoints } from './SectorSections.jsx'
import StockTimeline from './StockTimeline.jsx'
import StockProfile from './StockProfile.jsx'
import { LivePrice, StockMetrics, useStockQuote } from './StockQuote.jsx'
import SimilarCases from './SimilarCases.jsx'
import UpcomingEvents from './UpcomingEvents.jsx'
import { ReportMeta, Summary } from './common.jsx'

const NOT_FOUND = { status: 404 }

// 관계 보기(RelationPage)와 함께 사용
export function useReport(id) {
  const [state, setState] = useState({ report: null, error: null })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let ignore = false // 다른 리포트로 이동한 뒤 늦게 온 응답은 버림
    setState({ report: null, error: null })
    // 숫자가 아닌 번호는 조회하지 않음 (/reports/today가 홈 카드 API로 이어지는 것도 막음)
    const request = /^\d{1,15}$/.test(id) ? api.report(id) : Promise.reject(NOT_FOUND)
    request.then(
      (report) => ignore || setState({ report, error: null }),
      (error) => ignore || setState({ report: null, error }),
    )
    return () => {
      ignore = true
    }
  }, [id, attempt])

  // 홈에서 아래로 내린 채 열어도 맨 위부터 표시. 뒤로 가기는 브라우저가 기억한 위치 유지
  const navigationType = useNavigationType()
  useEffect(() => {
    if (navigationType === 'PUSH') window.scrollTo(0, 0)
  }, [id, navigationType])

  const reload = useCallback(() => setAttempt((n) => n + 1), [])
  return { ...state, reload }
}

// 리포트를 받기 전이나 받지 못했을 때의 화면
export function ReportStatus({ error, reload }) {
  if (error?.status === 401) return <RequireLogin title="리포트" />
  if (error?.status === 404) {
    return (
      <Empty
        title="없는 리포트예요"
        action={
          <Link to="/home" className="button primary">
            홈으로 가기
          </Link>
        }
      />
    )
  }
  if (error) return <ErrorState message={`리포트를 불러오지 못했어요. ${error.message}`} onRetry={reload} />
  return <Loading lines={4} label="리포트를 불러오는 중이에요" />
}

export default function ReportPage() {
  const { id } = useParams()
  const { report, error, reload } = useReport(id)
  const quote = useStockQuote(report?.kind === 'stock' ? report.report_id : null)
  if (!report) return <ReportStatus error={error} reload={reload} />

  const isMarket = report.kind === 'market'
  return (
    <article className="page report">
      <header className="hero">
        <div className="hero-text">
          <ReportMeta name={isMarket ? '오늘의 리포트' : report.sector_name ?? report.body.stock_name} report={report} />
          <h1 className="hero-title">{report.headline}</h1>
          {report.kind === 'stock' && <LivePrice quote={quote} />}
          <Summary lines={report.summary} />
        </div>
        <div className="hero-actions">
          <AskButton report={report} className="primary" />
          {report.kind !== 'stock' && report.claims.length > 0 && (
            <Link to={`/reports/${report.report_id}/relations`} className="button on-wine">
              관계 보기
            </Link>
          )}
        </div>
      </header>
      {isMarket && <MarketSections body={report.body} baseDate={report.base_date} />}
      {report.kind === 'sector' && <SectorSections report={report} />}
      {report.kind === 'stock' && <>
        <StockTimeline timeline={report.timeline} />
        <StockMetrics quote={quote} />
        <StockProfile profile={report.body.profile} />
        <SimilarCases key={report.report_id} reportId={report.report_id} />
      </>}
      <Changes changes={report.body.changes} isMarket={isMarket} />
      <UpcomingEvents events={report.body.calendar} />
      <ClaimList claims={report.claims} isMarket={isMarket} />
      <WatchPoints items={report.body.watch} />
      <EvidenceList report={report} />
    </article>
  )
}
