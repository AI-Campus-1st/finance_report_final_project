// 종목 리포트의 실시간 시세와 핵심 지표 (RPT-06). GET /api/reports/{id}/quote
// - 현재가(LivePrice)는 제목 아래, 핵심 지표(StockMetrics)는 차트와 재무 비교 사이. 같은 응답 1건을 함께 사용
import { api } from '../api.js'
import { ErrorState, Loading } from '../components/StatusView.jsx'
import useQuote from '../hooks/useQuote.js'
import { Change, SourceLink, shortDate } from './common.jsx'

export const STATUS = { open: '장 중', closed: '장 마감', halted: '거래정지' }

export const won = (x) => (x == null ? '-' : `${x.toLocaleString('ko-KR')}원`)
const withUnit = (x, unit) => (x == null ? '-' : `${x.toLocaleString('ko-KR', { minimumFractionDigits: 2 })}${unit}`)

// 1조원 이상은 1,031.87조원, 그보다 작으면 2,684억원
const marketCap = (x) => (x >= 1e12 ? withUnit(Math.round(x / 1e10) / 100, '조원') : `${Math.floor(x / 1e8).toLocaleString('ko-KR')}억원`)

// 응답의 시각은 한국 시간(+09:00)이라 글자를 그대로 잘라 씀
export const quoteTime = (asOf) => `${shortDate(asOf.slice(0, 10))} ${asOf.slice(11, 16)}`

// reportId가 없으면(시장, 산업군 리포트) 조회하지 않음
export const useStockQuote = (reportId) => useQuote(() => api.stockQuote(reportId), reportId, (data) => data.status === 'open')

export function LivePrice({ quote: { data, error } }) {
  if (!data) return <p className="small">{error ? '실시간 시세를 불러오지 못했어요' : '실시간 시세를 불러오는 중이에요'}</p>
  return (
    <div>
      <p>
        현재가 <strong className="stat-value">{won(data.price)}</strong>{' '}
        <strong className="nowrap">
          {data.change > 0 && '+'}{won(data.change)} (<Change value={data.change_pct} unit="%" />)
        </strong>
      </p>
      <p className="meta">
        <span>{STATUS[data.status]}</span>
        <span>{quoteTime(data.as_of)}</span>
        <span>네이버페이 증권</span>
      </p>
    </div>
  )
}

export function StockMetrics({ quote: { data, error, reload } }) {
  const metrics = data?.metrics
  const failed = data ? !metrics : error
  return (
    <section className="section">
      <h2 className="section-title">핵심 지표</h2>
      {failed && <ErrorState message="핵심 지표를 불러오지 못했어요" onRetry={reload} />}
      {!data && !error && <Loading lines={2} label="핵심 지표를 불러오는 중이에요" />}
      {metrics && (
        <>
          <dl className="stats">
            {[
              ['시가총액', marketCap(data.market_cap), '주가 × 상장주식 수'],
              ['PER', withUnit(metrics.per, '배'), `EPS ${won(metrics.eps)}`],
              ['PBR', withUnit(metrics.pbr, '배'), `BPS ${won(metrics.bps)}`],
              ['ROE', withUnit(metrics.roe, '%'), 'EPS ÷ BPS'],
              ['배당수익률', withUnit(metrics.dividend_yield, '%'), `주당배당금 ${won(metrics.dividend)}`],
            ].map(([name, value, basis]) => (
              <div key={name}>
                <dt className="small muted">{name}</dt>
                <dd className="stat-value">{value}</dd>
                <dd className="small muted">{basis}</dd>
              </div>
            ))}
          </dl>
          <p className="small muted">
            주가는 {quoteTime(data.as_of)} 시세
            {metrics.earnings_basis && `, EPS는 ${metrics.earnings_basis}까지 최근 4분기 순이익, BPS는 ${metrics.earnings_basis} 자본`}
            {metrics.dividend_basis && `, 배당금은 ${metrics.dividend_basis}`} 기준이에요
            {(metrics.per == null || metrics.pbr == null) && '. EPS나 BPS가 없거나 0 이하이면 계산하지 않고 "-"로 표시해요'}
          </p>
          <SourceLink url={data.source_url}>네이버페이 증권에서 보기</SourceLink>
        </>
      )}
    </section>
  )
}
