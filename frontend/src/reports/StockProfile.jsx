import { SourceLink, dartUrl, signed } from './common.jsx'

const METRICS = [
  ['revenue_growth', '매출 성장률'],
  ['op_margin', '영업이익률'],
  ['debt_ratio', '부채비율'],
]
const percent = (value) => (value == null ? '—' : `${value.toFixed(2)}%`)

function FinancialComparison({ data }) {
  return (
    <>
      <p className="meta">
        {data.year}년 사업보고서 · 같은 시장·업종의 다른 종목과 비교
      </p>
      <div className="table-scroll" role="region" aria-label="업종 재무비율 비교" tabIndex={0}>
        <table className="table">
          <thead>
            <tr>
              <th scope="col">지표</th>
              <th scope="col">이 종목</th>
              <th scope="col">업종 중앙값</th>
              <th scope="col">차이</th>
            </tr>
          </thead>
          <tbody>
            {METRICS.map(([key, label]) => {
              const row = data.metrics[key]
              return (
                <tr key={key}>
                  <th scope="row">{label}</th>
                  <td>{percent(row.value)}</td>
                  <td>{row.sample_count ? `${percent(row.peer_median)} (${row.sample_count}개)` : '자료 없음'}</td>
                  <td>{signed(row.gap, '%p', 2)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {data.rcept_no && <SourceLink url={dartUrl(data.rcept_no)}>사업보고서 원문</SourceLink>}
    </>
  )
}

export default function StockProfile({ profile }) {
  if (!profile) return null
  const { position, financial, financial_excluded: financialExcluded, audit, opinions } = profile
  return (
    <>
      <section className="section">
        <h2 className="section-title">업종 내 위치와 재무 비교</h2>
        {position ? (
          <p>
            {position.market} · {position.sector} · {position.rank == null
              ? '시가총액 순위 자료 없음'
              : <>시가총액 <strong>{position.rank}위 / {position.ranked_count}개</strong></>}
            <span className="meta">시가총액 기준 {position.date}</span>
          </p>
        ) : <p className="muted">기준일에 확인할 수 있는 업종 자료가 없어요.</p>}
        {financial && <FinancialComparison data={financial} />}
        {!financial && <p className="muted">{financialExcluded
          ? '금융업의 재무 구조를 고려해 재무비율 비교를 표시하지 않아요.'
          : '기준일까지 제출된 사업보고서 재무 자료가 없어요.'}</p>}
      </section>
      <section className="section">
        <h2 className="section-title">감사의견</h2>
        {audit ? (
          <>
            <p className="meta">{audit.year}년 사업보고서</p>
            {audit.opinions.some((item) => item.opinion === '적정') && (
              <p className="small muted">적정은 재무제표가 기준에 맞게 작성됐다는 뜻이에요</p>
            )}
            <ul className="list">
              {audit.opinions.map((item, index) => (
                <li key={index} className="source-row">
                  <strong>{item.opinion}</strong>
                  {item.auditor && <span className="meta">{item.auditor}</span>}
                  {item.emphasis && item.emphasis !== '-' && <p>강조사항 · {item.emphasis}</p>}
                </li>
              ))}
            </ul>
            <SourceLink url={dartUrl(audit.rcept_no)}>감사의견 원문</SourceLink>
          </>
        ) : <p className="muted">기준일에 확인할 수 있는 감사의견이 없어요.</p>}
      </section>
      <section className="section">
        <h2 className="section-title">애널리스트 의견</h2>
        <p className="meta">기준일 현재 수집된 증권사별 최신 제3자 의견 · 투자 권유가 아니에요</p>
        {opinions.length ? (
          <ul className="list">
            {opinions.map((item) => (
              <li key={item.broker} className="opinion-row">
                <strong>{item.broker}</strong>
                <span>{item.opinion}</span>
                <time dateTime={item.published_at} className="muted">{item.published_at}</time>
              </li>
            ))}
          </ul>
        ) : <p className="muted">기준일까지 수집된 증권사 의견이 없어요.</p>}
      </section>
    </>
  )
}
