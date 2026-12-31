// 산업군 목록과 흐름 (/sectors, RPT-04). GET /api/sectors/overview. 비로그인 포함 누구나
// - 정렬: 수익률순(선택한 기간), 최근 관심순(최근 1개월 뉴스 수, GET /api/sectors/news-counts), 가나다순
//   - 수익률순은 시장 대비 차이로 정렬. 모든 산업군에서 같은 시장 수익률을 뺀 값이라 수익률과 순서가 같음. 값이 없는 산업군은 맨 뒤
//   - 뉴스 수는 최근 관심순을 골랐을 때만 조회
// - 즐겨찾기: 줄마다 추가 버튼, [즐겨찾기]에서 추가한 산업군만 표시. 정렬과 기간은 전체 목록과 같음. 로그인 사용자만
// - 보기, 기간, 정렬은 주소(?view=&period=&sort=)에 두어 산업군을 보고 돌아와도 유지
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import { IconChevron } from '../components/icons.jsx'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import useRequest from '../hooks/useRequest.js'
import RequireLogin from '../pages/RequireLogin.jsx'
import { Change, PERIODS, shortDate } from '../reports/common.jsx'
import { FolderButton, useSectorFolder } from './SectorFolder.jsx'
import { sectorPath } from './paths.js'

const SORTS = [
  ['return', '수익률순'],
  ['interest', '최근 관심순'],
  ['name', '가나다순'],
]

const VIEWS = [
  ['all', '전체'],
  ['folder', '즐겨찾기'],
]

const byName = (a, b) => a.sector_name.localeCompare(b.sector_name, 'ko')
const byValue = (value) => (a, b) => (value(a) === value(b) ? byName(a, b) : value(b) - value(a))

function sortNote(sort, news) {
  if (sort === 'name') return '산업군 이름 순서예요'
  if (sort === 'return') return '수익률이 높은 순서예요. 큰 숫자는 산업군 수익률에서 시장 수익률을 뺀 값이에요'
  if (!news.news_to) return '수집한 뉴스가 없어 이름 순서로 보여 드려요'
  return `소속 종목이 나온 뉴스가 많은 순서예요. ${shortDate(news.news_from)}부터 ${shortDate(news.news_to)}까지의 기사예요`
}

function SectorRow({ sector, period, newsCount, folder }) {
  return (
    <li className="sector-row">
      <FolderButton name={sector.sector_name} folder={folder} />
      <Link to={sectorPath(sector.sector_name)} className="list-row">
        <span>
          <span className="list-title">{sector.sector_name}</span>
          {(sector.report_id || newsCount != null) && (
            <span className="meta">
              {sector.report_id && <span className="tag">리포트 있음</span>}
              {newsCount != null && <span>뉴스 {newsCount.toLocaleString('ko-KR')}건</span>}
            </span>
          )}
        </span>
        <span className="rank-value">
          <strong><Change value={sector[`excess_${period}`]} unit="%p" /></strong>
          <span className="small muted">수익률 <Change value={sector[`return_${period}`]} unit="%" /></span>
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

  const sort = SORTS.some(([key]) => key === params.get('sort')) ? params.get('sort') : SORTS[0][0]
  const view = params.get('view') === 'folder' ? 'folder' : 'all'
  const change = (name, value) => setParams({ view, period, sort, [name]: value }, { replace: true })

  const { isLoggedIn } = useAuth()
  const folder = useSectorFolder()
  const added = data?.sectors.filter((s) => folder.has(s.sector_name)) ?? []

  const isInterest = sort === 'interest'
  const news = useRequest(() => (isInterest ? api.sectorNewsCounts() : Promise.resolve({})), String(isInterest))
  const counts = isInterest ? news.data?.counts : null
  const order = {
    return: byValue((s) => s[`excess_${period}`] ?? -Infinity),
    interest: byValue((s) => counts?.[s.sector_name] ?? 0),
    name: byName,
  }
  const sectors = [...(view === 'folder' ? added : data?.sectors ?? [])].sort(order[sort])
  const isReady = !isInterest || counts != null

  const list = (
    <div className="section">
      <div className="chips" role="group" aria-label="기간">
        {PERIODS.map(([key, label]) => (
          <button key={key} type="button" aria-pressed={key === period} onClick={() => change('period', key)}>
            최근 {label}
          </button>
        ))}
      </div>
      <div className="sort-bar">
        <p className="small muted">{isReady && sortNote(sort, news.data)}</p>
        <select className="plain-select" aria-label="정렬" value={sort} onChange={(e) => change('sort', e.target.value)}>
          {SORTS.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {!isReady && news.error && (
        <ErrorState message={`뉴스 수를 불러오지 못했어요. ${news.error.message}`} onRetry={news.reload} />
      )}
      {!isReady && !news.error && <Loading lines={5} label="뉴스 수를 불러오는 중이에요" />}
      {isReady && (
        <ol className="list">
          {sectors.map((s) => (
            <SectorRow key={s.sector_name} sector={s} period={period} newsCount={counts?.[s.sector_name]} folder={folder} />
          ))}
        </ol>
      )}
    </div>
  )

  function folderView() {
    if (folder.error) return <ErrorState message={`즐겨찾기를 불러오지 못했어요. ${folder.error.message}`} onRetry={folder.reload} />
    if (!folder.ready) return <Loading lines={3} label="즐겨찾기를 불러오는 중이에요" />
    if (added.length > 0) return list
    return (
      <Empty
        title="아직 즐겨찾기한 산업군이 없어요"
        hint="산업군 이름 앞의 + 버튼을 누르면 여기에 모아 보여 드려요"
        action={
          <button type="button" className="primary" onClick={() => change('view', 'all')}>
            전체 산업군 보기
          </button>
        }
      />
    )
  }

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
      {data?.sectors.length === 0 && <Empty title="산업군 흐름을 준비 중이에요" />}
      {data?.sectors.length > 0 && (
        <>
          <div className="tabs" role="group" aria-label="보기">
            {VIEWS.map(([key, label]) => (
              <button key={key} type="button" aria-pressed={key === view} onClick={() => change('view', key)}>
                {label}
                {key === 'folder' && isLoggedIn && folder.ready && ` ${added.length}`}
              </button>
            ))}
          </div>
          {view === 'all' ? list : <RequireLogin title="즐겨찾기">{folderView()}</RequireLogin>}
        </>
      )}
    </section>
  )
}
