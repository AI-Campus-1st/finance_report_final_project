// 분석 문장 옆의 그래프와 표 (RPT-01·RPT-02). 저장된 계산 값(claim.values)만 사용하고 새로 계산하지 않음
// - 막대: 산업 동반 움직임, 종목 고유 움직임, 의견과 흐름 비교, 사건 집중, 재무 부담. 비교하는 값은 세로선으로 표시
// - 표: 실적 전환(두 기간의 영업이익), 감사 위험(사유), 상장 위험(사유와 공시일)
// - 등락률 막대는 오르면 빨강, 내리면 파랑. 건수와 비율은 방향이 없어 와인색
// - 값을 모두 글자로 함께 표시해 막대는 화면 읽기 프로그램에 읽히지 않음
import { Change, RECLASSIFIED, auditReasons, signed } from './common.jsx'

const count = (x) => `${x.toLocaleString('ko-KR')}건`
const ratio = (x) => `${x.toFixed(2)}%`
const change = (x) => signed(x, '%')
const eok = (x) => (x == null ? '-' : `${Math.round(x / 1e8).toLocaleString('ko-KR')}억원`)

// 규칙별 막대: title 값의 이름, target 비교하는 값의 이름, row 한 줄의 {name, value, target}
const BARS = {
  sector_move: {
    title: '산업군의 하루 등락률 중앙값',
    target: '시장',
    isChange: true,
    text: change,
    row: (i) => ({ name: i.sector_name, value: i.sector_median, target: i.market_median }),
  },
  stock_move: {
    title: '종목의 하루 등락률',
    target: '산업군',
    isChange: true,
    text: change,
    row: (i) => ({ name: i.stock_name, value: i.change, target: i.sector_median }),
  },
  opinion_gap: {
    title: '최근 1개월 수익률',
    target: '시장',
    isChange: true,
    text: change,
    row: (i) => ({ name: i.stock_name ?? i.sector_name, note: `${i.opinion} 의견`, value: i.return_1m, target: i.market_return_1m }),
  },
  event_surge: {
    title: '최근 1개월 공시 건수',
    target: '월평균',
    text: count,
    row: (i) => ({ name: i.sector_name, note: i.event_type, value: i.recent, target: i.monthly_average }),
  },
  financial_burden: {
    title: '부채비율',
    target: '산업군 기준',
    text: ratio,
    row: (i) => ({ name: i.stock_name, note: i.capital_impaired ? '자본잠식' : null, value: i.debt_ratio, target: i.sector_cutoff }),
  },
}

function BarRow({ row, spec, at }) {
  const zero = at(0)
  const end = row.value == null ? zero : at(row.value)
  const tone = !spec.isChange ? '' : row.value < 0 ? ' is-down' : ' is-up'
  return (
    <li>
      <span className="bars-name">
        {row.name} {row.note && <span className="small muted">{row.note}</span>}
      </span>
      <span className="bars-plot" aria-hidden="true">
        {row.value != null && (
          <span
            className={`bars-fill${tone}${row.value < 0 ? ' is-left' : ''}`}
            style={{ left: `${Math.min(zero, end)}%`, width: `${Math.abs(end - zero)}%` }}
          />
        )}
        <span className="bars-zero" style={{ left: `${zero}%` }} />
        {row.target != null && <span className="bars-target" style={{ left: `${at(row.target)}%` }} />}
      </span>
      <span className="rank-value">
        <strong>{row.value == null ? '-' : spec.isChange ? <Change value={row.value} unit="%" /> : spec.text(row.value)}</strong>
        {row.target != null && (
          <span className="small muted">
            {spec.target} {spec.text(row.target)}
          </span>
        )}
      </span>
    </li>
  )
}

function Bars({ spec, items, note }) {
  const rows = items.map(spec.row)
  const values = rows.flatMap((r) => [r.value, r.target]).filter((x) => x != null)
  const low = Math.min(0, ...values)
  const span = Math.max(0, ...values) - low
  if (span === 0) return null // 그릴 값이 없음
  const at = (x) => ((x - low) / span) * 100
  return (
    <figure className="claim-figure">
      <figcaption className="small muted">
        {spec.title}
        {rows.some((r) => r.target != null) && `, 세로선은 ${spec.target}`}
        {note}
      </figcaption>
      <ul className="bars">
        {rows.map((row, i) => (
          <BarRow key={i} row={row} spec={spec} at={at} />
        ))}
      </ul>
    </figure>
  )
}

function EarningsTable({ items, note, values }) {
  const { fiscal_year: year, period = `${year}년`, previous_period: previous = `${year - 1}년` } = items[0]
  const reclassified = values.reclassified ?? [] // 표에 없는 회사도 포함
  const table = (
    <div className="table-scroll claim-figure" tabIndex={0} role="region" aria-label="영업이익 비교 표">
      <table className="table">
        <caption>
          영업이익 비교{note}
        </caption>
        <thead>
          <tr>
            <th scope="col">회사</th>
            <th scope="col">{previous}</th>
            <th scope="col">{period}</th>
            <th scope="col">변화</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.stock_code}>
              <th scope="row">{i.stock_name}</th>
              <td>{eok(i.previous_operating_income)}</td>
              <td>{eok(i.operating_income)}</td>
              <td>
                {i.turn}
                {i.reclassified && (
                  <>
                    <br />
                    <span className="small muted">{RECLASSIFIED}</span>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
  if (reclassified.length === 0) return table
  return (
    <div className="claim-figure">
      {table}
      <p className="small muted">
        {RECLASSIFIED}이 있는 회사 {reclassified.length}곳: {reclassified.join(', ')}. 비용이나 사업을 다시 분류하면서 흑자와 적자가
        달라졌을 수 있어 공시 원문을 함께 확인해 주세요.
      </p>
    </div>
  )
}

function AuditTable({ items, note }) {
  return (
    <div className="claim-figure">
      <table className="table is-wrap">
        <caption>
          {items[0].fiscal_year}년 사업보고서{note}
        </caption>
        <thead>
          <tr>
            <th scope="col">회사</th>
            <th scope="col">사유</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.stock_code}>
              <th scope="row">{i.stock_name}</th>
              <td>{auditReasons(i).join(', ')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ListingTable({ items, note }) {
  return (
    <div className="claim-figure">
      <table className="table is-wrap">
        <caption>최근 공시로 본 상태와 시세 기준일의 거래 여부{note}</caption>
        <thead>
          <tr>
            <th scope="col">회사</th>
            <th scope="col">사유와 공시일</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.stock_code}>
              <th scope="row">
                {i.stock_name}{' '}
                {i.not_traded && <span className="small muted nowrap">거래 없음</span>}
              </th>
              <td>
                {i.reasons.map((r) => (
                  <div key={r.kind}>
                    {r.stage} <span className="small muted nowrap">{r.date}</span>
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const TABLES = { earnings_turn: EarningsTable, audit_risk: AuditTable, listing_risk: ListingTable }

export const hasClaimChart = ({ rule, values }) => (values.items ?? []).length > 0 && (rule in BARS || rule in TABLES)

export default function ClaimChart({ claim }) {
  const { count: total, items } = claim.values
  const note = total > items.length ? `. 전체 ${total}개 중 ${items.length}개` : ''
  const Table = TABLES[claim.rule]
  return Table ? <Table items={items} note={note} values={claim.values} /> : <Bars spec={BARS[claim.rule]} items={items} note={note} />
}
