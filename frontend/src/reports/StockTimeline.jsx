import { Suspense, lazy } from 'react'
import { Change, dartUrl, SourceLink } from './common.jsx'

// 차트를 내려받지 못해도 화면 전체가 멈추지 않게 함
const PriceChart = lazy(() =>
  import('./PriceChart.jsx').catch(() => ({ default: () => <p className="muted">차트를 불러오지 못했어요</p> })),
)

function RelatedSource({ link }) {
  if (link.rcept_no) {
    return (
      <li>
        <SourceLink url={dartUrl(link.rcept_no)}>{link.title}</SourceLink>
        <p className="meta">공시 접수 {link.date}{link.time ? ` ${link.time.slice(0, 5)}` : ' · 시각 미확인'}</p>
      </li>
    )
  }
  return (
    <li>
      <p>{link.text}</p>
      <p className="meta">이슈 수집 {link.date}</p>
      <ul>
        {link.sources.map((source) => (
          <li key={source.url}><SourceLink url={source.url}>{source.title || source.url}</SourceLink></li>
        ))}
      </ul>
    </li>
  )
}

export default function StockTimeline({ timeline }) {
  if (!timeline?.prices.length) return null
  const { prices, moves } = timeline
  return (
    <section className="section">
      <h2 className="section-title">주가 움직임과 같은 시기에 나온 자료</h2>
      <Suspense fallback={<div className="chart-box" />}>
        <PriceChart prices={prices} moves={moves} />
      </Suspense>
      {moves.length === 0 && <p className="muted">최근 60일에 연결된 자료가 없어요.</p>}
      {moves.map(({ date, change, links }) => (
        <details key={date} className="claim-evidence">
          <summary>{date} · <Change value={change} unit="%" /> · 자료 {links.length}건</summary>
          <ul className="list">
            {links.map((link) => <RelatedSource key={link.link_id} link={link} />)}
          </ul>
        </details>
      ))}
    </section>
  )
}
