// 관심 종목 종합 리포트 (/watchlist/report, WAT-03). POST /api/me/watchlist/report
// - 처음 열면 서버가 만들고, 오늘의 리포트가 바뀔 때까지 저장한 리포트를 표시. 본인만
// - 목록과 숫자, 제목, 고른 이유는 서버가 만든 값을 그대로 표시
import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import RequireLogin from '../pages/RequireLogin.jsx'
import { Change, RECLASSIFIED, SignedText, SourceLink, Summary, dartUrl, shortDate, todayKst } from '../reports/common.jsx'

const stockPath = (code) => `/reports/stocks/${encodeURIComponent(code)}`
const NO_CHANGE = { no_trade: '기준일에 거래가 없었어요', unknown: '등락률을 확인할 수 없어요' }

function Section({ title, children }) {
  return (
    <section className="section">
      <h2 className="section-title">{title}</h2>
      {children}
    </section>
  )
}

function FirstChecks({ items }) {
  return (
    <Section title="먼저 확인할 종목">
      {items.length === 0 ? (
        <p className="muted">오늘 먼저 확인할 종목이 없어요</p>
      ) : (
        <ol className="list pick-list">
          {items.map((s, i) => (
            <li key={s.stock_code} className="list-row">
              <div className="pick">
                <b className="pick-number" aria-hidden="true">{i + 1}</b>
                <div>
                  <p className="list-title">
                    {s.stock_name} <span className="tag">{s.label}</span>
                  </p>
                  <p><SignedText>{s.reason}</SignedText></p>
                </div>
              </div>
              <Link className="button small-button" to={stockPath(s.stock_code)}>
                <span className="visually-hidden">{s.stock_name}</span> 종목 리포트
              </Link>
            </li>
          ))}
        </ol>
      )}
    </Section>
  )
}

function Moves({ items, indices, baseDate }) {
  return (
    <Section title="내 종목 움직임">
      <p className="meta">
        <span>{shortDate(baseDate)} 하루</span>
        {indices.map((i) => (
          <span key={i.name}>{i.name} <Change value={i.change} unit="%" /></span>
        ))}
      </p>
      <table className="table is-wrap move-table">
        <caption className="visually-hidden">관심 종목의 하루 등락률과 같은 시장 지수와의 차이</caption>
        <thead>
          <tr>
            <th scope="col">종목</th>
            <th scope="col">등락률</th>
            <th scope="col">지수와 차이</th>
          </tr>
        </thead>
        <tbody>
          {items.map((s, i) => (
            <tr key={s.stock_code}>
              <th scope="row">
                <Link to={stockPath(s.stock_code)}>{s.stock_name}</Link>{' '}
                {i === 0 && items.length > 1 && s.change ? <span className="tag">가장 크게 움직임</span> : null}
                <br />
                <span className="small muted">{s.market} · {s.sector_name}</span>
              </th>
              {s.status === 'ok' ? (
                <>
                  <td><Change value={s.change} unit="%" /></td>
                  <td><Change value={s.index_gap} unit="%p" /></td>
                </>
              ) : (
                <td colSpan="2" className="small muted">{NO_CHANGE[s.status]}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  )
}

function Filings({ groups }) {
  return (
    <Section title="새로 나온 공시">
      {groups.length === 0 ? (
        <p className="muted">새로 나온 공시가 없어요</p>
      ) : (
        <ul className="list">
          {groups.map((g) => (
            <li key={g.stock_name} className="stock-group">
              <h3 className="list-title">
                {g.stock_name} <span className="small muted">{g.total}건</span>
              </h3>
              <ul className="list">
                {g.items.map((f) => (
                  <li key={f.rcept_no} className="source-row">
                    <SourceLink url={dartUrl(f.rcept_no)}>{f.title}</SourceLink>
                    <span className="meta"><span>공시</span><span>DART</span><span>{f.date}</span></span>
                  </li>
                ))}
              </ul>
              {g.total > g.items.length && <p className="small muted">이 밖에 {g.total - g.items.length}건이 더 있어요</p>}
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

function newsTags(group) {
  if (group.kind === 'sector') return ['산업군 소식']
  const kinds = new Set(group.items.map((i) => i.kind))
  return [...(kinds.has('press') ? ['보도자료'] : []), ...(kinds.has('news') ? ['회사 뉴스'] : [])]
}

function News({ groups }) {
  return (
    <Section title="관련 보도자료와 뉴스">
      {groups.length === 0 ? (
        <p className="muted">관련된 보도자료와 뉴스가 없어요</p>
      ) : (
        <ul className="list">
          {groups.map((g) => (
            <li key={g.names.join()} className="stock-group">
              <h3 className="list-title">
                {g.names.join(', ')} {newsTags(g).map((t) => <span key={t} className="tag">{t}</span>)}
              </h3>
              <ul className="list">
                {g.items.map((n) =>
                  n.kind === 'press' ? (
                    <li key={n.url} className="source-row">
                      <SourceLink url={n.url}>{n.title}</SourceLink>
                      <span className="meta">
                        <span>보도자료</span>
                        {n.publisher && <span>{n.publisher}</span>}
                        <span>{n.date}</span>
                      </span>
                    </li>
                  ) : (
                    <li key={n.text} className="source-row">
                      <span><SignedText>{n.text}</SignedText></span>
                      {n.sources.map((s) => (
                        <Fragment key={s.url}>
                          <SourceLink url={s.url}>{s.title || s.url}</SourceLink>
                          <span className="meta">
                            <span>기사</span>
                            {s.publisher && <span>{s.publisher}</span>}
                          </span>
                        </Fragment>
                      ))}
                    </li>
                  ),
                )}
              </ul>
            </li>
          ))}
        </ul>
      )}
      <p className="small muted">
        금융당국, 공정거래위원회, 한국거래소 등의 보도자료예요. 같은 시기에 나온 소식이며 주가의 원인을 뜻하지 않아요
      </p>
    </Section>
  )
}

function DifferentMoves({ items }) {
  if (items.length === 0) return null
  return (
    <Section title="산업군과 다르게 움직인 종목">
      <ul className="list">
        {items.map((s) => (
          <li key={s.stock_code} className="list-row">
            <div>
              <p className="list-title">{s.stock_name} <Change value={s.change} unit="%" /></p>
              <p className="small muted">
                {s.sector_name} 하루 중앙값 <Change value={s.sector_median} unit="%" />, 차이 <Change value={s.sector_gap} unit="%p" />
              </p>
            </div>
          </li>
        ))}
      </ul>
    </Section>
  )
}

function Earnings({ items }) {
  if (items.length === 0) return null
  return (
    <Section title="영업이익이 흑자나 적자로 바뀐 종목">
      <ul className="list">
        {items.map((s) => (
          <li key={s.stock_code} className="source-row">
            <p className="list-title">{s.stock_name} <span className="tag">{s.turn}</span></p>
            <p>{s.text}</p>
            {s.reclassified && (
              <p className="small muted">
                {RECLASSIFIED}이 있어요. 비용이나 사업을 다시 분류하면서 흑자와 적자가 달라졌을 수 있어 공시 원문을 함께 확인해 주세요
              </p>
            )}
            {s.rcept_no && <SourceLink url={dartUrl(s.rcept_no)}>{s.report_name}</SourceLink>}
          </li>
        ))}
      </ul>
    </Section>
  )
}

function Risks({ risks }) {
  const { checked, items, audit_unknown: unknown } = risks
  return (
    <Section title="주의할 점">
      {items.length === 0 ? (
        <p className="muted">{checked ? '해당하는 종목이 없어요' : '이 날짜의 판단 자료가 아직 없어요'}</p>
      ) : (
        <ul className="list">
          {items.map((r) => (
            <li key={`${r.stock_code}/${r.name}`} className="list-row">
              <div>
                <p className="list-title">{r.stock_name} <span className="tag is-bad">{r.name}</span></p>
                <p>{r.text}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
      {unknown.length > 0 && <p className="small muted">감사의견을 확인할 수 없는 종목: {unknown.join(', ')}</p>}
    </Section>
  )
}

function Report({ report, changed }) {
  const { body } = report
  const earnings = body.earnings ?? [] // 이전에 저장한 리포트에는 값이 없음
  return (
    <article className="page report">
      <header className="hero">
        <div className="hero-text">
          <p className="meta">
            <span>내 관심 종목 종합 리포트</span>
            <span>{shortDate(report.report_date)}</span>
            <span>시세 기준 {shortDate(report.base_date)}</span>
            <span>공시 기준 {shortDate(report.filing_date)}</span>
            {report.report_date !== todayKst() && <span className="tag">지난 리포트</span>}
          </p>
          <h1 className="hero-title">{report.headline}</h1>
          <Summary lines={report.summary} />
        </div>
      </header>
      {changed && <p className="notice small">바꾼 종목은 다음 리포트부터 반영돼요</p>}
      <FirstChecks items={body.first} />
      <Moves items={body.moves} indices={body.indices} baseDate={report.base_date} />
      <Filings groups={body.filings} />
      <News groups={body.news} />
      <DifferentMoves items={body.different} />
      <Earnings items={earnings} />
      <Risks risks={body.risks} />
      {body.unchanged.length > 0 && (
        <Section title="변화 없는 종목">
          <ul className="stock-boxes">
            {body.unchanged.map((name) => <li key={name} className="list-title">{name}</li>)}
          </ul>
          <p className="small muted">새 공시와 관련 소식이 없고 하루 등락률이 ±5% 안이에요</p>
        </Section>
      )}
    </article>
  )
}

function WatchlistReportBody() {
  const [state, setState] = useState({ result: null, error: null })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let ignore = false
    setState({ result: null, error: null })
    window.scrollTo(0, 0)
    api.openWatchlistReport().then(
      (result) => ignore || setState({ result, error: null }),
      (error) => ignore || setState({ result: null, error }),
    )
    return () => {
      ignore = true
    }
  }, [attempt])

  const { result, error } = state
  const toWatchlist = (
    <Link to="/watchlist" className="button primary">
      관심 종목으로 가기
    </Link>
  )
  if (error?.status === 404) return <Empty title={error.message} action={toWatchlist} />
  if (error) return <ErrorState message={error.message} onRetry={() => setAttempt((n) => n + 1)} />
  if (!result) return <Loading lines={4} label="종합 리포트를 준비하는 중이에요" />
  if (!result.report) {
    return <Empty title="등록한 관심 종목이 없어요" hint="종목을 등록하면 종합 리포트를 볼 수 있어요" action={toWatchlist} />
  }
  return <Report report={result.report} changed={result.changed} />
}

export default function WatchlistReportPage() {
  return (
    <RequireLogin title="종합 리포트">
      <WatchlistReportBody />
    </RequireLogin>
  )
}
