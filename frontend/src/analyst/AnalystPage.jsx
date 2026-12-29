// 애널리스트 탭 (F-54): 업계 분석 요약과 업종별 증권사 의견. 로그인 사용자만
// - GET /api/analyst/sectors 응답을 그대로 표시
import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import RequireLogin from '../pages/RequireLogin.jsx'

function AnalystBody() {
  const [state, setState] = useState({ loading: true, data: null, error: null })

  function load() {
    setState({ loading: true, data: null, error: null })
    api
      .analystSectors()
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((e) => setState({ loading: false, data: null, error: e.message }))
  }

  // 처음 화면에 나타날 때 한 번 불러옴 (빈 배열 []: 다시 실행할 조건 없음)
  useEffect(load, [])

  if (state.loading) return <Loading />
  if (state.error) return <ErrorState message={state.error} onRetry={load} />

  const { summary, sectors, as_of: asOf } = state.data

  return (
    <>
      {/* E09 안내·출처: 의견이 없어도 유지 */}
      <p className="notice warn small">
        증권사 의견이며 투자 권유가 아니에요. 출처: 미래에셋증권 리서치 리포트
      </p>

      {/* E10 업계 분석 요약: 요약본 없으면 숨김. 문장은 줄바꿈으로 구분되어 옴 */}
      {summary && (
        <article className="soft-panel summary-lines">
          <h2 className="section-title">업계 분석 요약</h2>
          {summary.text.split('\n').map((line) => (
            <p key={line}>
              {line}
            </p>
          ))}
          <p className="small muted">AI가 증권사 의견을 요약했어요 ({summary.generated_on})</p>
        </article>
      )}

      {sectors.length === 0 ? (
        <Empty title="아직 수집된 의견이 없어요" />
      ) : (
        <ul className="sector-list">
          {sectors.map((s) => (
            <li key={s.sector}>
              <div className="row-between">
                <h2 className="section-title">{s.sector}</h2>
                <span className="small muted nowrap">기준일 {asOf}</span>
              </div>
              <p className="meta">
                {['비중확대', '중립', '비중축소'].map((level) => (
                  <span key={level}>
                    {level} {s.counts[level] ?? 0}
                  </span>
                ))}
              </p>
              <ul className="list">
                {s.opinions.map((o) => (
                  <li key={o.broker} className="opinion-row">
                    <span>{o.broker}</span>
                    <span className="meta">
                      <strong>{o.opinion}</strong>
                      <span>{o.published_at}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

export default function AnalystPage() {
  return (
    <section className="page">
      <h1 className="page-title">애널리스트 의견</h1>
      <RequireLogin title="애널리스트 의견">
        <AnalystBody />
      </RequireLogin>
    </section>
  )
}
