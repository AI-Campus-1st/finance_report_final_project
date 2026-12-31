import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { ErrorState, Loading } from '../components/StatusView.jsx'
import { Change, dartUrl, SourceLink } from './common.jsx'

function CaseTable({ item }) {
  return (
    <details className="claim-evidence">
      <summary>{item.event_type} · {item.event_date}</summary>
      <p><SourceLink url={dartUrl(item.rcept_no)}>기준 공시 원문</SourceLink></p>
      {item.periods.length === 0 ? (
        <p className="muted">비교할 수 있는 과거 사례가 아직 없어요.</p>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table className="table">
            <caption className="visually-hidden">{item.event_type} 이후 기간별 수익률 중앙값</caption>
            <thead>
              <tr>
                <th scope="col">기간</th>
                <th scope="col">표본</th>
                <th scope="col">공시 종목</th>
                <th scope="col">산업군</th>
                <th scope="col">같은 기간 비교 종목</th>
              </tr>
            </thead>
            <tbody>
              {item.periods.map((period) => (
                <tr key={period.days}>
                  <th scope="row">{period.days}거래일</th>
                  <td>{period.sample_count}건</td>
                  <td><Change value={period.stock_median} unit="%" /></td>
                  <td><Change value={period.sector_median} unit="%" /> ({period.sector_sample_count}건)</td>
                  <td><Change value={period.control_median} unit="%" /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  )
}

export default function SimilarCases({ reportId }) {
  const [state, setState] = useState({})
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setState({})
    api.similarCases(reportId, controller.signal).then(
      (data) => { if (!controller.signal.aborted) setState({ data }) },
      (error) => { if (!controller.signal.aborted) setState({ error }) },
    )
    return () => controller.abort()
  }, [reportId, attempt])

  const { data, error } = state
  return (
    <section className="section">
      <h2 className="section-title">비슷한 사례</h2>
      {error && <ErrorState message={error.message} onRetry={() => setAttempt((n) => n + 1)} />}
      {!data && !error && <Loading lines={2} label="과거 사례를 불러오는 중이에요" />}
      {data && <>
        <p className="muted">시세 기준 {data.as_of} · {data.notice}</p>
        {data.cases.length === 0 && <p className="muted">이 종목에서 분석할 공시 사건이 없어요.</p>}
        {data.cases.map((item) => <CaseTable key={item.rcept_no} item={item} />)}
      </>}
    </section>
  )
}
