import { dartUrl, signed, SourceLink } from './common.jsx'

function PriceChart({ prices, moves }) {
  const width = 720
  const height = 160
  const padding = 12
  const closes = prices.map(({ close }) => close)
  const low = Math.min(...closes)
  const high = Math.max(...closes)
  const byDate = new Set(moves.map(({ date }) => date))
  const points = prices.map(({ date, close }, i) => ({
    date,
    x: padding + (i / Math.max(prices.length - 1, 1)) * (width - 2 * padding),
    y: low === high ? height / 2 : height - padding - ((close - low) / (high - low)) * (height - 2 * padding),
  }))
  return (
    <figure style={{ margin: 0 }}>
      <svg viewBox={`0 0 ${width} ${height}`} width="100%" role="img"
        aria-label="KRX 종가 추이. 자료가 연결된 거래일은 점으로 표시">
        <polyline fill="none" stroke="currentColor" strokeWidth="2"
          points={points.map(({ x, y }) => `${x},${y}`).join(' ')} />
        {points.filter(({ date }) => prices.length === 1 || byDate.has(date)).map(({ date, x, y }) => (
          <circle key={date} cx={x} cy={y} r={5} fill="currentColor">
            <title>{date}</title>
          </circle>
        ))}
      </svg>
      <figcaption className="meta">
        <span>{prices[0].date}~{prices.at(-1).date}</span>
        <span>KRX 원 종가 {low.toLocaleString('ko-KR')}~{high.toLocaleString('ko-KR')}원</span>
      </figcaption>
    </figure>
  )
}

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
      <PriceChart prices={prices} moves={moves} />
      {moves.length === 0 && <p className="muted">이 기간에 연결된 자료가 없어요.</p>}
      {moves.map(({ date, change, links }) => (
        <details key={date} className="claim-evidence">
          <summary>{date} · {signed(change, '%', 2)} · 자료 {links.length}건</summary>
          <ul className="list">
            {links.map((link) => <RelatedSource key={link.link_id} link={link} />)}
          </ul>
        </details>
      ))}
    </section>
  )
}
