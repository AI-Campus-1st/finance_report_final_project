// 리포트에 사용한 근거 목록: 분석 문장의 공시, 이슈의 기사, 증권사 의견을 모아 중복 제거. 없으면 숨김
import { IconChevron } from '../components/icons.jsx'
import { SourceLink, dartUrl, receiptDate } from './common.jsx'

function collect({ body, claims }) {
  const found = new Map()
  const add = (key, item) => found.has(key) || found.set(key, { key, ...item })

  for (const e of claims.flatMap((c) => c.evidence)) {
    if (e.type === 'disclosure')
      add(e.rcept_no, { kind: '공시', label: e.title || '공시 원문', url: dartUrl(e.rcept_no), from: e.stock_name, date: receiptDate(e.rcept_no) })
  }
  for (const s of (body.issues ?? []).flatMap((issue) => issue.sources))
    add(s.url, { kind: '기사', label: s.title || s.url, url: s.url, from: s.publisher, date: s.published_at })
  for (const o of body.analyst ?? [])
    add(`${o.broker}/${o.post_id}`, { kind: '제3자 의견', label: `${o.target} ${o.opinion}`, from: o.broker, date: o.published_at })
  return [...found.values()]
}

export default function EvidenceList({ report }) {
  const sources = collect(report)
  if (sources.length === 0) return null
  return (
    <details className="section section-fold">
      <summary>
        <h2 className="section-title">근거 자료</h2>
        <IconChevron />
      </summary>
      <ul className="list">
        {sources.map((s) => (
          <li key={s.key} className="source-row">
            <SourceLink url={s.url}>{s.label}</SourceLink>
            <span className="meta">
              <span>{s.kind}</span>
              {s.from && <span>{s.from}</span>}
              {s.date && <span>{s.date}</span>}
            </span>
          </li>
        ))}
      </ul>
    </details>
  )
}
