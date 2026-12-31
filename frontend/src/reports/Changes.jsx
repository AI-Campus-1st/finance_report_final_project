// 직전 리포트와 달라진 회사 (GEN-02). 시장·산업군 리포트 공통
// - 값은 저장된 body.changes를 그대로 표시. 비교하지 않은 리포트와 항목을 추가하기 전에 만든 리포트는 숨김
// - 산업군 리포트는 달라진 회사가 없으면 숨김. 해소 공시 없이 빠진 회사는 수만 표시
import { Link } from 'react-router-dom'
import { SourceLink, dartUrl, shortDate } from './common.jsx'

const LABELS = { new: '새로 해당', stage: '내용 바뀜', solved: '해소' }

function changeText({ change, before, after }) {
  if (change === 'new') return after
  return `${before} → ${change === 'solved' ? '해소' : after}`
}

export default function Changes({ changes, isMarket }) {
  if (!changes || changes.rule_changed) return null
  const { items, dropped, skipped, since } = changes
  if (items.length === 0 && !isMarket) return null
  return (
    <section className="section">
      <div>
        <h2 className="section-title">직전 리포트와 달라진 회사</h2>
        <p className="small muted">{shortDate(since)} 뒤에 접수된 공시로 상장 위험, 감사 위험, 재무 부담, 실적 전환 판단이 달라진 회사예요</p>
      </div>
      {items.length === 0 ? (
        <p className="muted">새 공시로 달라진 회사가 없어요</p>
      ) : (
        <ul className="list">
          {items.map((i) => (
            <li key={`${i.rule}/${i.stock_code}/${i.rcept_no}/${i.after}`} className="source-row">
              <span className="list-title">
                <Link to={`/reports/stocks/${encodeURIComponent(i.stock_code)}`}>{i.stock_name}</Link> {changeText(i)}
              </span>
              <span className="meta">
                <span className="tag">{LABELS[i.change]}</span>
                <span>{i.rule_name}</span>
                {isMarket && <span>{i.sector_name}</span>}
                <span>{shortDate(i.date)} 접수</span>
              </span>
              <span className="small"><SourceLink url={dartUrl(i.rcept_no)}>{i.title || '공시 원문'}</SourceLink></span>
            </li>
          ))}
        </ul>
      )}
      {dropped > 0 && (
        <p className="small muted">해소 공시 없이 판단에서 빠진 회사가 {dropped}곳 있어요. 대부분 조회 기간이 지난 것이며, 문제가 해결됐다는 뜻은 아니에요</p>
      )}
      {skipped.length > 0 && <p className="small muted">{skipped.join(', ')}은 기준 보고서가 바뀌어 비교하지 않았어요</p>}
    </section>
  )
}
