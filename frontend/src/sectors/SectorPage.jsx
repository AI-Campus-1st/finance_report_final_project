// 산업군 1개 (/sectors/:name, RPT-04·RPT-05): 최근 1·3·6개월 흐름, 최신 리포트, 지난 리포트
// - 흐름은 산업군 목록과 같은 응답(GET /api/sectors/overview) 사용. 비로그인 포함 누구나
// - 리포트(GET /api/reports?sector_name=)는 로그인 사용자만. 비로그인이면 그 자리에 로그인 안내
// - 제목 옆에 내 폴더 담기 버튼 (SectorFolder)
// - 최신 리포트 카드의 [챗봇에게 질문하기]는 그 리포트로 챗봇 창 열기
// - 리포트를 제공하지 않는 산업군은 로그인과 관계없이 준비 중 안내
import { useEffect } from 'react'
import { Link, useNavigationType, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { IconChevron } from '../components/icons.jsx'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import useRequest from '../hooks/useRequest.js'
import RequireLogin from '../pages/RequireLogin.jsx'
import AskButton from '../reports/AskButton.jsx'
import { DetailLink, ReportMeta, Summary, TrendTable, shortDate } from '../reports/common.jsx'
import { FolderButton, useSectorFolder } from './SectorFolder.jsx'

function PastReports({ reports }) {
  return (
    <section className="section">
      <h2 className="section-title">지난 리포트</h2>
      {reports.length === 0 ? (
        <p className="muted">지난 리포트가 없어요</p>
      ) : (
        <ul className="list">
          {reports.map((r) => (
            <li key={r.report_id}>
              <Link to={`/reports/${r.report_id}`} className="list-row">
                <span>
                  <span className="list-title">{r.headline}</span>
                  <span className="meta">{r.report_date}</span>
                </span>
                <IconChevron />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function SectorReports({ name }) {
  const { data, error, reload } = useRequest(() => api.sectorReports(name), name)
  if (error) return <ErrorState message={`리포트를 불러오지 못했어요. ${error.message}`} onRetry={reload} />
  if (!data) return <Loading label="리포트를 불러오는 중이에요" />
  if (data.length === 0) return <Empty title="이 산업군 리포트는 준비 중이에요" />

  const [latest, ...past] = data
  return (
    <>
      <article className="card">
        <ReportMeta name="최신 리포트" report={latest} />
        <h2 className="section-title">{latest.headline}</h2>
        <Summary lines={latest.summary} />
        <div className="actions">
          <DetailLink report={latest} name="최신 리포트" className="primary block-mobile" />
          <AskButton report={latest} />
        </div>
      </article>
      <PastReports reports={past} />
    </>
  )
}

export default function SectorPage() {
  const { name } = useParams()
  const { data, error, reload } = useRequest(api.sectorsOverview)
  const folder = useSectorFolder()

  // 목록을 내린 채 열어도 맨 위부터 표시
  const navigationType = useNavigationType()
  useEffect(() => {
    if (navigationType === 'PUSH') window.scrollTo(0, 0)
  }, [name, navigationType])

  if (error) return <ErrorState message={`산업군 흐름을 불러오지 못했어요. ${error.message}`} onRetry={reload} />
  if (!data) return <Loading lines={4} label="산업군 흐름을 불러오는 중이에요" />
  if (data.sectors.length === 0) return <Empty title="산업군 흐름을 준비 중이에요" />

  const sector = data.sectors.find((s) => s.sector_name === name)
  if (!sector) {
    return (
      <Empty
        title="없는 산업군이에요"
        action={
          <Link to="/sectors" className="button primary">
            산업군 목록 보기
          </Link>
        }
      />
    )
  }

  return (
    <section className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">{name}</h1>
          <p className="small muted">시세 기준 {shortDate(data.base_date)}</p>
        </div>
        <FolderButton name={name} folder={folder} />
      </div>
      <section className="section">
        <h2 className="section-title">최근 흐름</h2>
        <TrendTable trend={sector} />
      </section>
      {sector.report_id ? (
        <RequireLogin title={`${name} 리포트`}>
          <SectorReports name={name} />
        </RequireLogin>
      ) : (
        <Empty title="이 산업군 리포트는 준비 중이에요" />
      )}
    </section>
  )
}
