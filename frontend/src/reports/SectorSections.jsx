// 산업군 리포트 본문 (RPT-02): 산업 흐름, 주요 사건, 주요 이슈, 대표 기업 비교, 감사의견, 애널리스트 의견, 확인할 점
// - 값은 저장된 body를 그대로 표시. 감사의견은 감사 위험 분석 문장의 값 사용
// - filing_date, new_events, audit_unknown이 없는 이전 리포트는 시세 기준일로 표시하고 새 사건 목록과 확인 불가 회사 수를 숨김
import { Suspense, lazy } from 'react'
import { Link } from 'react-router-dom'
import { IconChevron } from '../components/icons.jsx'
import { Issues, OpinionList } from './MarketSections.jsx'
import { Change, PERIODS, SignedText, SourceLink, TrendTable, auditReasons, dartUrl, shortDate } from './common.jsx'

// 차트를 내려받지 못해도 화면 전체가 멈추지 않게 함. 같은 값이 옆의 표에 있음
const TrendChart = lazy(() =>
  import('./TrendChart.jsx').catch(() => ({ default: () => <p className="muted">차트를 불러오지 못했어요. 값은 표에서 볼 수 있어요</p> })),
)

// 사건 5종 (shared/ontology.json의 event.types)과 표시 이름
const EVENT_LABELS = {
  유상증자: '유상증자',
  전환사채: '전환사채',
  최대주주변경: '최대주주 변경',
  감자: '감자',
  회사분할: '회사 분할',
}

const ratio = (x) => (x == null ? '-' : `${x.toFixed(2)}%`)

function Flow({ trend }) {
  return (
    <section className="section">
      <div>
        <h2 className="section-title">산업 흐름</h2>
        <p className="small muted">시가총액이 큰 회사를 더 크게 반영한 수익률이에요</p>
      </div>
      {PERIODS.every(([key]) => trend[`return_${key}`] == null) ? (
        <p className="muted">계산할 시세가 부족해요</p>
      ) : (
        <div className="cols">
          <Suspense fallback={<div className="chart-box" />}>
            <TrendChart trend={trend} />
          </Suspense>
          <TrendTable trend={trend} />
        </div>
      )}
    </section>
  )
}

function StockLink({ code, children }) {
  return code ? <Link to={`/reports/stocks/${encodeURIComponent(code)}`}>{children}</Link> : children
}

function NewEvents({ events }) {
  if (!events?.length) return null
  return (
    <div>
      <h3 className="eyebrow">새로 접수된 사건 공시</h3>
      <ul className="list">
        {events.map((e) => (
          <li key={e.rcept_no} className="source-row">
            <SourceLink url={dartUrl(e.rcept_no)}>{e.title}</SourceLink>
            <span className="meta">
              <strong><StockLink code={e.stock_code}>{e.stock_name}</StockLink></strong>
              <span>{EVENT_LABELS[e.event_type] ?? e.event_type}</span>
              <span>{e.event_date} 접수</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function EventCounts({ events }) {
  if (Object.values(events).every((e) => e.recent === 0)) return <p className="muted">최근 1개월 사건이 없어요</p>
  return (
    <table className="table is-wrap">
      <caption>사건 종류별 공시 건수</caption>
      <thead>
        <tr>
          <th scope="col">종류</th>
          <th scope="col">최근 1개월</th>
          <th scope="col">이전 12개월 월평균</th>
        </tr>
      </thead>
      <tbody>
        {Object.entries(EVENT_LABELS).map(([type, label]) => (
          <tr key={type}>
            <th scope="row">{label}</th>
            <td>{events[type]?.recent ?? 0}건</td>
            <td>{events[type]?.monthly_average ?? 0}건</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Leaders({ leaders, year }) {
  return (
    <section className="section">
      <div>
        <h2 className="section-title">대표 기업 비교</h2>
        <p className="small muted">시가총액이 큰 순서로 {leaders.length}개 회사예요</p>
      </div>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="대표 기업 재무비율 비교 표">
        <table className="table">
          <caption>재무비율, {year}년 사업보고서 기준</caption>
          <thead>
            <tr>
              <th scope="col">회사</th>
              <th scope="col">매출 성장률</th>
              <th scope="col">영업이익률</th>
              <th scope="col">부채비율</th>
            </tr>
          </thead>
          <tbody>
            {leaders.map((s) => (
              <tr key={s.stock_code}>
                <th scope="row"><StockLink code={s.stock_code}>{s.stock_name}</StockLink></th>
                <td><Change value={s.revenue_growth} unit="%" /></td>
                <td>{ratio(s.op_margin)}</td>
                <td>{ratio(s.debt_ratio)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Audit({ values, unknown, unknownCompanies, year }) {
  const { count = 0, items = [] } = values ?? {}
  return (
    <section className="section">
      <div>
        <h2 className="section-title">감사의견</h2>
        <p className="small muted">{year}년 사업보고서 기준. 적정은 재무제표가 기준에 맞게 작성됐다는 뜻이에요</p>
      </div>
      {count === 0 ? (
        <p className="muted">해당 회사가 없어요</p>
      ) : (
        <>
          <p>
            한정·부적정·의견거절을 받았거나 계속기업 불확실성이 적힌 회사 <strong>{count}개</strong>
            {count > items.length && ` 중 시가총액 상위 ${items.length}개`}
          </p>
          <ul className="list">
            {items.map((item) => (
              <li key={item.stock_code} className="opinion-row">
                <span className="list-title">{item.stock_name}</span>
                <span>{auditReasons(item).join(', ')}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {unknownCompanies?.length ? (
        <details className="claim-evidence">
          <summary>감사의견을 확인할 수 없는 회사 {unknown}개 <IconChevron /></summary>
          <ul className="list">
            {unknownCompanies.map(({ stock_code, stock_name }) => (
              <li key={stock_code}><StockLink code={stock_code}>{stock_name}</StockLink></li>
            ))}
          </ul>
        </details>
      ) : (unknown != null && <p className="small muted">감사의견을 확인할 수 없는 회사 {unknown}개</p>)}
    </section>
  )
}

function Opinions({ opinions }) {
  return (
    <section className="section">
      <div>
        <h2 className="section-title">애널리스트 의견</h2>
        <p className="small muted">증권사가 최근 1개월에 낸 제3자 의견이며 투자 권유가 아니에요</p>
      </div>
      {opinions.length === 0 ? (
        <p className="muted">최근 의견 없음</p>
      ) : (
        <>
          <p>
            의견 {opinions.length}건, 증권사 {new Set(opinions.map((o) => o.broker)).size}곳
          </p>
          <OpinionList opinions={opinions} />
        </>
      )}
    </section>
  )
}

// 분석 문장 다음에 표시. 없으면 숨김
export function WatchPoints({ items = [] }) {
  if (items.length === 0) return null
  return (
    <section className="section">
      <h2 className="section-title">확인할 점</h2>
      <ul className="report-summary">
        {items.map((text) => (
          <li key={text}><SignedText>{text}</SignedText></li>
        ))}
      </ul>
    </section>
  )
}

export default function SectorSections({ report }) {
  const { body, claims } = report
  return (
    <>
      <Flow trend={{ ...body.trend, sector_name: report.sector_name }} />
      <section className="section">
        <div>
          <h2 className="section-title">주요 사건</h2>
          <p className="small muted">공시 기준 {shortDate(body.filing_date ?? report.base_date)}</p>
        </div>
        <NewEvents events={body.new_events} />
        <EventCounts events={body.events} />
      </section>
      <Issues title="주요 이슈" issues={body.issues ?? []} />
      <Leaders leaders={body.leaders} year={body.fiscal_year} />
      <Audit
        values={claims.find((c) => c.rule === 'audit_risk')?.values}
        unknown={body.audit_unknown}
        unknownCompanies={body.audit_unknown_companies}
        year={body.fiscal_year}
      />
      <Opinions opinions={body.analyst ?? []} />
    </>
  )
}
