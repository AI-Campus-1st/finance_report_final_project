// 관계 보기 (/reports/:id/relations, RPT-07). 리포트 1건의 산업군, 회사, 사건·판단, 근거 자료를 왼쪽에서 오른쪽으로 연결
// - 분석 문장을 고르면 관련된 길을 진하게 표시하고 앞으로 옮김. 고른 문장은 주소의 claim에 저장해 뒤로 가기에도 유지
// - 산업군은 산업군 화면, 회사는 종목 리포트, 공시는 원문으로 이동. 시세와 의견은 원문 주소가 없어 이동하지 않음
// - 휴대폰에서는 같은 목록을 위에서 아래로 표시 (styles.css의 "관계 보기")
import { useMemo, useRef } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Empty } from '../components/StatusView.jsx'
import { sectorPath } from '../sectors/paths.js'
import { ReportStatus, useReport } from './ReportPage.jsx'
import { ReportMeta } from './common.jsx'
import { buildRelations, relatedFirst } from './relations.js'

const COLUMNS = ['산업군', '회사', '사건·판단', '근거 자료']

function Node({ node }) {
  const content = (
    <>
      <span className="relation-label">{node.label}</span>
      <span className="relation-sub">{node.sub}</span>
    </>
  )
  const className = `relation-node is-${node.kind}`
  if (node.kind === 'sector') return <Link className={className} to={sectorPath(node.label)}>{content}</Link>
  if (node.kind === 'company') {
    return <Link className={className} to={`/reports/stocks/${encodeURIComponent(node.key)}`}>{content}</Link>
  }
  if (node.url) {
    return (
      <a className={className} href={node.url} target="_blank" rel="noopener noreferrer">
        {content}
        <span className="visually-hidden">새 창에서 원문 열기</span>
      </a>
    )
  }
  return <div className={className}>{content}</div>
}

function Tree({ nodes, selected, parent }) {
  return (
    <ul>
      {relatedFirst(nodes, selected).map((node) => {
        const state = selected == null ? '' : node.seqs.has(selected) ? 'is-on' : 'is-off'
        const skip = parent === 'sector' && node.kind === 'step' ? 'is-skip' : ''
        return (
          <li key={node.key} className={`${state} ${skip}`}>
            <Node node={node} />
            {node.children.length > 0 && <Tree nodes={node.children} selected={selected} parent={node.kind} />}
          </li>
        )
      })}
    </ul>
  )
}

export default function RelationPage() {
  const { id } = useParams()
  const { report, error, reload } = useReport(id)
  const [params, setParams] = useSearchParams()
  const graph = useRef(null)
  const { sectors, hidden } = useMemo(() => buildRelations(report ?? { claims: [] }), [report])

  if (!report) return <ReportStatus error={error} reload={reload} />

  const back = (
    <Link to={`/reports/${report.report_id}`} className="button">
      리포트 보기
    </Link>
  )
  if (sectors.length === 0) return <Empty title="이 리포트에는 표시할 관계가 없어요" action={back} />

  const drawn = new Set(sectors.flatMap((s) => [...s.seqs]))
  const claims = report.claims.filter((c) => drawn.has(c.seq))
  const selected = claims.find((c) => String(c.seq) === params.get('claim'))?.seq ?? null
  const select = (seq) => {
    setParams(seq === null ? {} : { claim: seq }, { replace: true, preventScrollReset: true })
    // 휴대폰처럼 그림이 화면 아래에 있으면 바뀐 내용이 보이도록 이동
    if (seq !== null && graph.current.getBoundingClientRect().top > window.innerHeight * 0.7) graph.current.scrollIntoView()
  }

  return (
    <article className="page">
      <header className="page-head">
        <div>
          <ReportMeta name={report.kind === 'market' ? '오늘의 리포트' : report.sector_name} report={report} />
          <h1 className="page-title">관계 보기</h1>
          <p className="muted">{report.headline}</p>
        </div>
        {back}
      </header>

      <section className="section">
        <h2 className="section-title">분석 문장</h2>
        <p className="small muted">문장을 누르면 관련된 연결을 진하게 표시해요</p>
        <div className="relation-claims">
          <button type="button" aria-pressed={selected === null} onClick={() => select(null)}>
            전체 보기
          </button>
          {claims.map((c) => (
            <button key={c.seq} type="button" aria-pressed={selected === c.seq} onClick={() => select(c.seq)}>
              {c.text}
            </button>
          ))}
        </div>
      </section>

      <section className="section" ref={graph}>
        <h2 className="section-title">연결된 자료</h2>
        <p className="small muted">
          선은 자료가 서로 연결된다는 뜻이고, 주가가 움직인 원인을 뜻하지 않아요. 일반 분석은 대표 근거를 표시하고, 유상증자·재무 부담은 회사별 공시와 재무 근거를 함께 표시해요.
          {hidden > 0 && ` 산업군을 확인할 수 없는 근거 ${hidden}개는 그림에서 제외했어요.`}
        </p>
        <div className="relation-graph">
          <div className="relation-columns" aria-hidden="true">
            {COLUMNS.map((name) => (
              <span key={name}>{name}</span>
            ))}
          </div>
          <Tree nodes={sectors} selected={selected} />
        </div>
      </section>
    </article>
  )
}
