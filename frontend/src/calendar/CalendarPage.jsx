// 금융 캘린더 (/calendar, CAL-01). GET /api/calendar?month=YYYY-MM. 비로그인 포함 누구나
// - 달력의 칸: 시장 일정은 이름, 실적발표와 배당락은 회사 수. 639px 이하는 일정 수만 표시
// - 날짜를 누르면 그날의 일정과 공시 원문 링크 표시. 처음에는 오늘, 다른 달은 일정이 있는 첫 날
// - 같은 날 같은 종류의 회사가 5개 이상이면 회사 목록을 접어서 표시
// - 로그인한 회원의 관심 종목(WAT-01) 일정은 칸에 별과 이름으로 표시하고, 고른 날의 맨 위에 모음. 조회하지 못하면 강조 없이 표시
// - 달과 날짜는 주소(?month=&day=)에 두어 다른 화면을 보고 돌아와도 유지
import { Fragment } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import { IconBack, IconChevron, IconStar } from '../components/icons.jsx'
import { ErrorState, Loading } from '../components/StatusView.jsx'
import useRequest from '../hooks/useRequest.js'
import { SourceLink, dartUrl, shortDate, todayKst } from '../reports/common.jsx'

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토']
// pipeline/process/financial_calendar.py의 kind와 달력 칸에 쓰는 짧은 이름
const SHORT_LABELS = {
  rate_kr: '한국 금리',
  rate_us: '미국 금리',
  rate_jp: '일본 금리',
  cpi_kr: '한국 물가',
  cpi_us: '미국 물가',
  holiday_kr: '한국 휴장',
  holiday_us: '미국 휴장',
  expiry: '만기일',
}
const COMPANY_LABELS = { earnings: '실적발표', ex_dividend: '배당락' }
const FOLD_FROM = 5 // 이 수부터 회사 목록을 접음

const nameOf = (event) => event.title.slice(0, -COMPANY_LABELS[event.kind].length).trim() // '삼성전자 배당락' → '삼성전자'
const byTitle = (a, b) => a.title.localeCompare(b.title, 'ko')
const iso = (date) => date.toISOString().slice(0, 10)
const shiftMonth = (month, count) => {
  const [y, m] = month.split('-').map(Number)
  return iso(new Date(Date.UTC(y, m - 1 + count, 1))).slice(0, 7)
}

// 달력의 주 목록. 이 달이 아닌 칸은 null
function weeksOf(month) {
  const [y, m] = month.split('-').map(Number)
  const blanks = new Date(Date.UTC(y, m - 1, 1)).getUTCDay()
  const count = new Date(Date.UTC(y, m, 0)).getUTCDate()
  const cells = [...Array(blanks).fill(null), ...Array.from({ length: count }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`)]
  while (cells.length % 7) cells.push(null)
  return Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7))
}

function DayCell({ day, events, watched, today, selected, onSelect }) {
  const market = events.filter((e) => e.kind in SHORT_LABELS)
  return (
    <button
      type="button"
      className={day < today ? 'calendar-day is-past' : 'calendar-day'}
      aria-pressed={selected}
      aria-current={day === today ? 'date' : undefined}
      onClick={() => onSelect(day)}
    >
      <span className="calendar-date">
        {Number(day.slice(8))}
        <span className="visually-hidden">일</span>
      </span>
      {market.map((e) => (
        <span key={e.kind} className="calendar-mark">
          {SHORT_LABELS[e.kind]}
        </span>
      ))}
      {Object.entries(COMPANY_LABELS).map(([kind, label]) => {
        const companies = events.filter((e) => e.kind === kind)
        const mine = companies.filter((e) => watched.has(e.stock_code)).sort(byTitle)
        return (
          <Fragment key={kind}>
            {companies.length > 0 && (
              <span className="calendar-mark">
                {label} {companies.length}
              </span>
            )}
            {mine.length > 0 && (
              <span className="calendar-watch">
                <IconStar />
                <span>
                  <span className="visually-hidden">관심 종목 {label} </span>
                  {nameOf(mine[0])}
                </span>
                {mine.length > 1 && <span> 외 {mine.length - 1}</span>}
              </span>
            )}
          </Fragment>
        )
      })}
      {events.length > 0 && <span className="calendar-count">{events.length}건</span>}
    </button>
  )
}

function CompanyList({ events, text }) {
  return (
    <ul className="calendar-companies small">
      {events.map((e) => (
        <li key={`${e.kind}/${e.stock_code}`}>
          <SourceLink url={dartUrl(e.rcept_no)}>{text(e)}</SourceLink>
        </li>
      ))}
    </ul>
  )
}

function DayEvents({ day, events, watched }) {
  const weekday = WEEKDAYS[new Date(`${day}T00:00:00Z`).getUTCDay()]
  const market = events.filter((e) => e.kind in SHORT_LABELS)
  const stocks = events.filter((e) => e.kind in COMPANY_LABELS).sort(byTitle)
  const mine = stocks.filter((e) => watched.has(e.stock_code))
  return (
    <section className="section" aria-live="polite">
      <h2 className="section-title">
        {shortDate(day)} {weekday}요일
      </h2>
      {events.length === 0 && <p className="muted">등록된 일정이 없어요</p>}
      {mine.length > 0 && (
        <div>
          <h3 className="eyebrow calendar-watch-title">
            <IconStar /> 관심 종목 일정 {mine.length}건
          </h3>
          <CompanyList events={mine} text={(e) => e.title} />
        </div>
      )}
      {market.length > 0 && (
        <ul className="list">
          {market.map((e) => (
            <li key={e.title} className="list-row">
              <span className="list-title">{e.title}</span>
            </li>
          ))}
        </ul>
      )}
      {Object.entries(COMPANY_LABELS).map(([kind, label]) => {
        const companies = stocks.filter((e) => e.kind === kind)
        if (companies.length === 0) return null
        const title = `${label} ${companies.length}개 회사`
        const list = <CompanyList events={companies} text={nameOf} />
        // 날짜를 바꾸면 다시 접힌 상태로 시작하도록 key에 날짜를 넣음
        return companies.length >= FOLD_FROM ? (
          <details key={`${day}/${kind}`} className="claim-evidence">
            <summary>
              {title} <IconChevron />
            </summary>
            {list}
          </details>
        ) : (
          <div key={kind}>
            <h3 className="eyebrow">{title}</h3>
            {list}
          </div>
        )
      })}
    </section>
  )
}

export default function CalendarPage() {
  const [params, setParams] = useSearchParams()
  const today = todayKst()
  const month = /^20\d\d-(0[1-9]|1[0-2])$/.test(params.get('month') ?? '') ? params.get('month') : today.slice(0, 7)
  const { data, error, reload } = useRequest(() => api.calendar(month), month)
  const { user } = useAuth()
  const watchlist = useRequest(() => (user ? api.watchlist() : Promise.resolve(null)), user?.nickname)
  const watched = new Set(watchlist.data?.items.map((item) => item.code))

  const byDay = {}
  for (const event of data ?? []) (byDay[event.event_date] ??= []).push(event)
  const weeks = weeksOf(month)
  const asked = weeks.flat().includes(params.get('day')) ? params.get('day') : null
  const day = asked ?? (today.startsWith(month) ? today : Object.keys(byDay)[0])
  const move = (count) => setParams({ month: shiftMonth(month, count) }, { replace: true })

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">금융 캘린더</h1>
          <p className="small muted">날짜는 한국 시간 기준이에요. 실적발표와 배당락은 공시로 날짜를 확인한 회사만 표시해요</p>
          {watched.size > 0 && (
            <p className="small muted calendar-watch-title">
              <IconStar /> 별 표시가 있는 날에는 관심 종목의 일정이 있어요
            </p>
          )}
        </div>
        <div className="calendar-nav">
          <button type="button" className="icon-button" aria-label="이전 달" onClick={() => move(-1)}>
            <IconBack />
          </button>
          <strong aria-live="polite">
            {Number(month.slice(0, 4))}년 {Number(month.slice(5))}월
          </strong>
          <button type="button" className="icon-button" aria-label="다음 달" onClick={() => move(1)}>
            <IconChevron />
          </button>
        </div>
      </div>
      {error && <ErrorState message={`일정을 불러오지 못했어요. ${error.message}`} onRetry={reload} />}
      {!data && !error && <Loading lines={5} label="일정을 불러오는 중이에요" />}
      {data && (
        <div className="cols">
          <table className="calendar">
            <caption className="visually-hidden">날짜를 누르면 그날의 일정을 볼 수 있어요</caption>
            <thead>
              <tr>
                {WEEKDAYS.map((name) => (
                  <th key={name} scope="col">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {weeks.map((week, i) => (
                <tr key={i}>
                  {week.map((cell, n) => (
                    <td key={n}>
                      {cell && (
                        <DayCell
                          day={cell}
                          events={byDay[cell] ?? []}
                          watched={watched}
                          today={today}
                          selected={cell === day}
                          onSelect={(value) => setParams({ month, day: value }, { replace: true })}
                        />
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {day ? <DayEvents day={day} events={byDay[day] ?? []} watched={watched} /> : <p className="muted">이 달에 등록된 일정이 없어요</p>}
        </div>
      )}
    </section>
  )
}
