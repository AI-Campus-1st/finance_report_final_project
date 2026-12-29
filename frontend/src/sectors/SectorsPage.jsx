// 산업군 목록과 흐름 (/sectors, RPT-04). GET /api/sectors/overview. 비로그인 포함 누구나
// - 선택한 기간의 시장 대비 차이가 큰 순서. 값이 없는 산업군은 맨 뒤
// - 기간은 주소(?period=)에 두어 산업군을 보고 돌아와도 유지
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { IconChevron } from '../components/icons.jsx'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import useRequest from '../hooks/useRequest.js'
import { PERIODS, shortDate, signed } from '../reports/common.jsx'
import { sectorPath } from './paths.js'

function SectorRow({ sector, period }) {
  return (
    <li>
      <Link to={sectorPath(sector.sector_name)} className="list-row">
        <span>
          <span className="list-title">{sector.sector_name}</span>
          {sector.report_id && (
            <span>
              <span className="tag">리포트 있음</span>
            </span>
          )}
        </span>
        <span className="rank-value">
          <strong>{signed(sector[`excess_${period}`], '%p')}</strong>
          <span className="small muted">수익률 {signed(sector[`return_${period}`], '%')}</span>
        </span>
        <IconChevron />
      </Link>
    </li>
  )
}

export default function SectorsPage() {
  const { data, error, reload } = useRequest(api.sectorsOverview)
  const [params, setParams] = useSearchParams()
  const period = PERIODS.some(([key]) => key === params.get('period')) ? params.get('period') : PERIODS[0][0]

  const excess = (s) => s[`excess_${period}`] ?? -Infinity
  const sectors = data && [...data.sectors].sort((a, b) => (excess(a) === excess(b) ? 0 : excess(b) - excess(a)))

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">산업군</h1>
          {data?.base_date && <p className="small muted">시세 기준 {shortDate(data.base_date)}</p>}
        </div>
      </div>
      {error && <ErrorState message={`산업군 흐름을 불러오지 못했어요. ${error.message}`} onRetry={reload} />}
      {!data && !error && <Loading lines={5} label="산업군 흐름을 불러오는 중이에요" />}
      {sectors?.length === 0 && <Empty title="산업군 흐름을 준비 중이에요" />}
      {sectors?.length > 0 && (
        <div className="section">
          <div className="chips" role="group" aria-label="기간">
            {PERIODS.map(([key, label]) => (
              <button key={key} type="button" aria-pressed={key === period} onClick={() => setParams({ period: key }, { replace: true })}>
                최근 {label}
              </button>
            ))}
          </div>
          <p className="small muted">시장 대비 차이가 큰 순서예요. 산업군 수익률에서 시장 수익률을 뺀 값이에요</p>
          <ol className="list">
            {sectors.map((s) => (
              <SectorRow key={s.sector_name} sector={s} period={period} />
            ))}
          </ol>
        </div>
      )}
    </section>
  )
}
