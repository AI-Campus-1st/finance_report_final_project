// 홈 탭 오늘의 뉴스 카드(SCR-14-E01·E02)와 상세 팝업(POP-13). screen_spec 21절
// - E01 일반 시황 카드는 누구나, E02 관심 업종 카드는 로그인 사용자에게 개인화 업종 카드가 있을 때만 (GET /api/news/today)
// - E01은 와인색 강조 영역(화면에 1개)과 [자세히 보기] 버튼, E02는 통째로 누르는 카드
// - 누르면 POP-13: 헤드라인, 요약, 심화 내용(사전 용어 툴팁), 출처
// - 뉴스 카드가 없으면 E01 자리에 "오늘의 뉴스를 준비 중이에요", 불러오기 실패는 E01 자리에만 [다시 시도]
// - 로그인 상태가 바뀌거나 관심 업종을 바꾸면(SECTOR_EVENT) 다시 조회
// - 용어 풀이 툴팁(CMP-02): 요약과 팝업의 헤드라인·요약·심화 내용 안의 사전 용어(DB 용어 사전, GET /api/glossary)
//   - E02 카드는 전체가 버튼이라 버튼 안에 버튼을 넣을 수 없어 nested 툴팁(글자, 마우스 올림으로 열림) 사용
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import GlossaryText from '../components/GlossaryText.jsx'
import Modal from '../components/Modal.jsx'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import { SECTOR_EVENT } from './SectorPickModal.jsx'

// 'YYYY-MM-DD' → 'M월 D일'
function shortDate(iso) {
  const [, m, d] = iso.split('-').map(Number)
  return `${m}월 ${d}일`
}

// 작은 제목: 일반 시황은 "오늘의 뉴스", 업종 카드는 "관심 업종 업종명"
function cardTitle(card) {
  return card.kind === 'sector' ? `관심 업종 ${card.sector_name}` : '오늘의 뉴스'
}

function useNewsToday(isLoggedIn) {
  const [state, setState] = useState({ loading: true, data: null, error: null })

  const reload = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: null }))
    api
      .newsToday()
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((e) => setState({ loading: false, data: null, error: e.message }))
  }, [])

  useEffect(() => {
    reload()
    window.addEventListener(SECTOR_EVENT, reload)
    return () => window.removeEventListener(SECTOR_EVENT, reload)
  }, [reload, isLoggedIn])

  return { ...state, reload }
}

// E01 일반 시황: 강조 영역
function NewsHero({ card, onOpen }) {
  return (
    <article className="hero">
      <div className="hero-text">
        <p className="meta muted">
          <span>{cardTitle(card)}</span>
          <span>{shortDate(card.brief_date)}</span>
        </p>
        <h2 className="hero-title">{card.headline}</h2>
        <ul className="news-summary">
          {card.summary.map((s, i) => (
            <li key={i}>
              <GlossaryText text={s} />
            </li>
          ))}
        </ul>
      </div>
      <button type="button" className="primary" onClick={() => onOpen(card)}>
        자세히 보기
      </button>
    </article>
  )
}

// E02 관심 업종: 통째로 누르는 카드
function NewsCard({ card, onOpen }) {
  return (
    <button type="button" className="card news-card" onClick={() => onOpen(card)}>
      <span className="meta">
        <span>{cardTitle(card)}</span>
        <span>{shortDate(card.brief_date)}</span>
      </span>
      <strong className="section-title">{card.headline}</strong>
      <span className="news-summary">
        {card.summary.map((s, i) => (
          <span key={i}>
            <GlossaryText text={s} nested />
          </span>
        ))}
      </span>
    </button>
  )
}

// 홈 탭 뉴스 카드 묶음 (E01 → E02)
export default function NewsCards({ isLoggedIn }) {
  const { loading, data, error, reload } = useNewsToday(isLoggedIn)
  const [open, setOpen] = useState(null) // 상세 팝업을 연 카드

  if (loading && !data) return <Loading lines={2} label="오늘의 뉴스를 불러오는 중이에요" />
  if (error) return <ErrorState message={`오늘의 뉴스를 불러오지 못했어요. ${error}`} onRetry={reload} />

  return (
    <>
      {data.market ? (
        <NewsHero card={data.market} onOpen={setOpen} />
      ) : (
        <Empty title="오늘의 뉴스를 준비 중이에요" />
      )}
      {data.sector && <NewsCard card={data.sector} onOpen={setOpen} />}
      {open && <NewsDetailModal card={open} onClose={() => setOpen(null)} />}
    </>
  )
}

/* ---------- POP-13 오늘의 뉴스 상세 ---------- */

// 출처 한 줄: 기사 제목(없으면 주소) 링크 + 매체·날짜
function SourceItem({ source }) {
  let label = source.title
  if (!label) {
    try {
      label = new URL(source.url).hostname
    } catch {
      label = source.url
    }
  }
  return (
    <li className="small">
      <a href={source.url} target="_blank" rel="noopener noreferrer">
        {label}
      </a>
      <span className="meta">
        {source.publisher && <span>{source.publisher}</span>}
        {source.published_at && <span>{source.published_at}</span>}
      </span>
    </li>
  )
}

function NewsDetailModal({ card, onClose }) {
  const [state, setState] = useState({ loading: true, data: null, error: null })

  const load = useCallback(() => {
    setState({ loading: true, data: null, error: null })
    api
      .newsDetail(card.brief_id)
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((e) => setState({ loading: false, data: null, error: e.message }))
  }, [card.brief_id])

  useEffect(load, [load])

  const d = state.data

  return (
    <Modal title={cardTitle(card)} onClose={onClose} className="is-wide news-modal">
      <p className="small muted">{shortDate(card.brief_date)}</p>
      <p className="section-title">
        <GlossaryText text={card.headline} />
      </p>
      <div className="news-summary">
        {card.summary.map((s, i) => (
          <p key={i}>
            <GlossaryText text={s} />
          </p>
        ))}
      </div>
      {state.loading && <Loading lines={3} />}
      {state.error && <ErrorState message={state.error} onRetry={load} />}
      {d && (
        <>
          <div className="news-body">
            {d.body.split('\n').filter(Boolean).map((para, i) => (
              <p key={i}>
                <GlossaryText text={para} />
              </p>
            ))}
          </div>
          {d.sources.length > 0 && (
            <div className="news-sources">
              <p className="eyebrow">출처</p>
              <ul>
                {d.sources.map((s, i) => (
                  <SourceItem key={s.url ?? i} source={s} />
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </Modal>
  )
}
