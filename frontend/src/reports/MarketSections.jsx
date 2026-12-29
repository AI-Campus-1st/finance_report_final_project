// 오늘의 리포트 본문 (RPT-01): 시장 흐름, 산업군 순위, 주요 사건, 오늘의 이슈, 애널리스트 의견
// - 값은 저장된 body를 그대로 표시. 이슈와 의견은 자료가 없으면 항목을 숨김
import { Link } from 'react-router-dom'
import GlossaryText from '../components/GlossaryText.jsx'
import { sectorPath } from '../sectors/paths.js'
import { SourceLink, dartUrl, signed } from './common.jsx'

const RANK_COUNT = 3

function MarketFlow({ indices, rates, baseDate }) {
  const items = [
    ...indices.map((x) => ({
      ...x,
      text: x.value.toLocaleString('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
      change: signed(x.change, '%', 2),
      against: '전 거래일 대비',
    })),
    ...rates.map((x) => ({ ...x, text: `${x.value.toFixed(3)}%`, change: signed(x.change, '%p', 3), against: '직전 발표일 대비' })),
  ]
  if (items.length === 0) return null
  return (
    <section className="section">
      <h2 className="section-title">시장 흐름</h2>
      <dl className="stats">
        {items.map((x) => (
          <div key={x.code}>
            <dt className="small muted">{x.name}</dt>
            <dd className="stat-value">{x.text}</dd>
            <dd className="small">
              {x.against} <strong className="nowrap">{x.change}</strong>
            </dd>
            {x.date !== baseDate && <dd className="small muted">{x.date} 발표</dd>}
          </div>
        ))}
      </dl>
    </section>
  )
}

// 누르면 그 산업군 화면으로 이동
function RankList({ title, sectors }) {
  return (
    <div>
      <h3 className="eyebrow">{title}</h3>
      <ol className="list">
        {sectors.map((s) => (
          <li key={s.sector_name}>
            <Link to={sectorPath(s.sector_name)} className="list-row">
              <span className="list-title">{s.sector_name}</span>
              <span className="rank-value">
                <strong>{signed(s.excess_1m, '%p', 2)}</strong>
                <span className="small muted">수익률 {signed(s.return_1m, '%', 2)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </div>
  )
}

function SectorRanks({ sectors }) {
  const ranked = sectors.filter((s) => s.excess_1m != null).sort((a, b) => b.excess_1m - a.excess_1m)
  if (ranked.length === 0) return null
  const strong = ranked.slice(0, RANK_COUNT)
  const weak = ranked.slice(RANK_COUNT).slice(-RANK_COUNT).reverse() // 강한 순위와 겹치지 않게 나머지에서 고름
  return (
    <section className="section">
      <div>
        <h2 className="section-title">산업군 순위</h2>
        <p className="small muted">최근 1개월 수익률에서 시장 수익률을 뺀 차이예요</p>
      </div>
      <div className="ranks">
        <RankList title="시장보다 강한 순서" sectors={strong} />
        {weak.length > 0 && <RankList title="시장보다 약한 순서" sectors={weak} />}
      </div>
    </section>
  )
}

function Events({ events }) {
  return (
    <section className="section">
      <h2 className="section-title">주요 사건</h2>
      {events.length === 0 ? (
        <p className="muted">주요 공시가 없어요</p>
      ) : (
        <ul className="list">
          {events.map((e) => (
            <li key={e.rcept_no} className="source-row">
              <SourceLink url={dartUrl(e.rcept_no)}>{e.title}</SourceLink>
              <span className="meta">
                <strong>{e.stock_name}</strong>
                <span>{e.sector_name}</span>
                <span>{e.date} 접수</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Issues({ issues }) {
  if (issues.length === 0) return null
  return (
    <section className="section">
      <h2 className="section-title">오늘의 이슈</h2>
      <ul className="list">
        {issues.map((issue, i) => (
          <li key={i} className="source-row">
            <p>
              <GlossaryText text={issue.text} />
            </p>
            {(issue.sectors.length > 0 || issue.companies.length > 0) && (
              <p className="meta">
                {[...issue.sectors, ...issue.companies].map((name) => (
                  <span key={name}>{name}</span>
                ))}
              </p>
            )}
            <ul className="evidence-items small">
              {issue.sources.map((s) => (
                <li key={s.url}>
                  <SourceLink url={s.url}>{s.title || s.url}</SourceLink>
                  <span className="meta">
                    {s.publisher && <span>{s.publisher}</span>}
                    {s.published_at && <span>{s.published_at}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Opinions({ opinions, headline }) {
  if (opinions.length === 0) return null
  return (
    <section className="section">
      <div>
        <h2 className="section-title">애널리스트 의견</h2>
        <p className="small muted">증권사가 낸 제3자 의견이며 투자 권유가 아니에요</p>
      </div>
      {headline && (
        <p>
          <GlossaryText text={headline} />
        </p>
      )}
      <ul className="list">
        {opinions.map((o) => (
          <li key={`${o.broker}/${o.post_id}`} className="list-row">
            <span>
              <span className="list-title">{o.target}</span>
              <span className="meta">
                <span>{o.broker}</span>
                <span>{o.published_at}</span>
              </span>
            </span>
            <strong className="nowrap">{o.opinion}</strong>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default function MarketSections({ body, baseDate }) {
  return (
    <>
      <MarketFlow indices={body.market.indices} rates={body.market.rates} baseDate={baseDate} />
      <SectorRanks sectors={body.sectors} />
      <Events events={body.events} />
      <Issues issues={body.issues ?? []} />
      <Opinions opinions={body.analyst ?? []} headline={body.analyst_headline} />
    </>
  )
}
