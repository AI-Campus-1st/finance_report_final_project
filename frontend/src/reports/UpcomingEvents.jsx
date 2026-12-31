// 예정된 일정과 일정 전 움직임 (GEN-07). 시장·산업군·종목 리포트 공통
// - 값은 저장된 body.calendar를 그대로 표시. 일정이 없거나 항목을 추가하기 전에 만든 리포트는 숨김
import { Change, SourceLink, dartUrl, shortDate } from './common.jsx'

export default function UpcomingEvents({ events = [] }) {
  if (events.length === 0) return null
  return (
    <section className="section">
      <div>
        <h2 className="section-title">예정된 일정</h2>
        <p className="small muted">일정 10거래일 전 종가부터 시세 기준일까지의 움직임이에요. 일정이 움직임의 원인이라는 뜻은 아니에요</p>
      </div>
      <ul className="list">
        {events.map((e) => (
          <li key={`${e.date}/${e.title}`} className="source-row">
            <span className="list-title">
              {shortDate(e.date)} {e.rcept_no ? <SourceLink url={dartUrl(e.rcept_no)}>{e.title}</SourceLink> : e.title}
            </span>
            <span className="meta">
              <span>{shortDate(e.since)}부터</span>
              {e.moves.map((m) => (
                <span key={m.name}>
                  {m.name} <strong><Change value={m.change} unit={m.unit} digits={m.unit === '%p' ? 3 : 2} /></strong>
                </span>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
