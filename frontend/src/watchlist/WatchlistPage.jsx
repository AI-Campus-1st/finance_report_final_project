// 관심 종목 관리 (WAT-01, docs/spec/functions.md 4-4)
// - 주요 메뉴 [관심 종목]. 로그인 사용자만
// - 종합 리포트 카드: 등록한 종목이 있고 오늘의 리포트가 있을 때 맨 위에 표시 (WAT-03)
// - 종목 검색: 종목명 또는 6자리 코드 → 후보(종목명, 코드, 시장). 후보를 누르면 바로 등록. 등록한 종목은 "등록됨"
// - 종목 목록: 종목명, 현재가와 등락률, 코드, 업종, 등록일, 최근 1개월 비교 한 줄, [애널리스트 의견](WAT-02), 휴지통 아이콘(삭제), "N / 30종목"
// - 개인정보 안내
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import AnalystStockModal from '../analyst/AnalystStockModal.jsx'
import { api } from '../api.js'
import { IconTrash } from '../components/icons.jsx'
import { ErrorState, Loading } from '../components/StatusView.jsx'
import useDebounced from '../hooks/useDebounced.js'
import useQuote from '../hooks/useQuote.js'
import RequireLogin from '../pages/RequireLogin.jsx'
import { STATUS, quoteTime, won } from '../reports/StockQuote.jsx'
import { Change, SignedText, shortDate } from '../reports/common.jsx'
import { trendLine } from './watchSummary.js'

const WATCHLIST_LIMIT = 30 // 서버(backend/app/watchlist.py)와 같은 값
const SEARCH_DELAY_MS = 300
const NO_MATCH = '일치하는 종목이 없어요. 종목명이나 6자리 코드를 확인해 주세요'

/* ---------- 종합 리포트 카드 ---------- */

// 날짜는 종합 리포트가 함께 쓰는 오늘의 리포트 기준. 불러오지 못하면 카드를 표시하지 않음
function ReportEntry({ count }) {
  const [market, setMarket] = useState(null)

  useEffect(() => {
    let alive = true
    api
      .reportsToday()
      .then((d) => alive && setMarket(d.market))
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [])

  if (!market) return null
  return (
    <div className="card entry-card">
      <div>
        <p className="meta">
          <span>오늘의 종합 리포트</span>
          <span>{shortDate(market.report_date)}</span>
          <span>시세 기준 {shortDate(market.base_date)}</span>
        </p>
        <h2 className="section-title">내 관심 종목에서 확인할 일을 모아 보세요</h2>
        <p className="muted">등록한 {count}종목의 움직임, 새 공시, 관련 보도자료와 뉴스</p>
      </div>
      <Link to="/watchlist/report" className="button primary block-mobile">
        종합 리포트 보기
      </Link>
    </div>
  )
}

/* ---------- 종목 검색 ---------- */

function StockSearch({ inputRef, registered, full, onPick }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null) // null: 검색 전, []: 일치 없음
  const q = useDebounced(query.trim(), SEARCH_DELAY_MS)

  useEffect(() => {
    if (!q) {
      setResults(null)
      return undefined
    }
    let alive = true
    api
      .searchStocks(q)
      .then((d) => alive && setResults(d.items))
      .catch(() => alive && setResults([]))
    return () => {
      alive = false
    }
  }, [q])

  async function pick(stock) {
    const ok = await onPick(stock)
    if (ok) {
      setQuery('')
      setResults(null)
    }
  }

  return (
    <div className="stock-search">
      <input
        ref={inputRef}
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="종목명 또는 6자리 코드"
        aria-label="종목 검색"
        maxLength={30}
        disabled={full}
      />
      {full && <p className="small muted">최대 30종목까지 등록할 수 있어요</p>}
      {results?.length === 0 && <p className="small muted">{NO_MATCH}</p>}
      {results?.length > 0 && (
        <ul className="stock-results" aria-label="검색 결과">
          {results.map((s) => {
            const done = registered.has(s.code)
            return (
              <li key={s.code}>
                <button type="button" className="stock-result" disabled={done} onClick={() => pick(s)}>
                  <strong>{s.name}</strong>
                  <span className="meta">
                    <span>{s.code}</span>
                    <span>{s.market}</span>
                  </span>
                  {done && <span className="tag">등록됨</span>}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

/* ---------- 종목 목록 ---------- */

const isMarketOpen = (quotes) => Object.values(quotes).some((q) => q.status === 'open')

// 목록의 현재가가 언제 값인지 안내. 종목마다 마지막 거래 시각이 달라 가장 늦은 시각 표시
function QuoteStatus({ data, error }) {
  const asOf = Object.values(data ?? {}).map((q) => q.as_of).sort().at(-1)
  if (!asOf) return <p className="small muted">{error ? '실시간 시세를 불러오지 못했어요' : '실시간 시세를 불러오는 중이에요'}</p>
  return (
    <p className="meta">
      <span>현재가 {quoteTime(asOf)}</span>
      <span>{isMarketOpen(data) ? STATUS.open : STATUS.closed}</span>
      <span>네이버페이 증권</span>
    </p>
  )
}

function WatchRow({ stock, quote, trend, onRemove, onOpinion, busy }) {
  const lacking = stock.data_status === 'insufficient'
  return (
    <li className="list-row watch-row">
      <div>
        <p className="list-title">
          {stock.name} {lacking && <span className="tag">데이터 부족</span>}
        </p>
        <p>
          <strong>{won(quote?.price)}</strong> {quote && <Change value={quote.change_pct} unit="%" />}{' '}
          {quote?.status === 'halted' && <span className="tag">{STATUS.halted}</span>}
        </p>
        <p className="meta">
          <span>{stock.code}</span>
          <span>{stock.sector}</span>
          <span>{stock.added_on} 등록</span>
        </p>
        {trend && <p className="small"><SignedText>{trend}</SignedText></p>}
        {lacking && !trend && <p className="small muted">데이터가 쌓이면 최근 1개월 비교를 볼 수 있어요</p>}
      </div>
      <div className="watch-actions">
        <Link className="button primary small-button" to={'/reports/stocks/' + encodeURIComponent(stock.code)}>
          종목 리포트
        </Link>
        <button type="button" className="small-button" onClick={() => onOpinion(stock)}>
          애널리스트 의견
        </button>
        <button
          type="button"
          className="icon-button"
          aria-label={`${stock.name} 삭제`}
          title="삭제"
          disabled={busy}
          onClick={() => onRemove(stock)}
        >
          <IconTrash />
        </button>
      </div>
    </li>
  )
}

/* ---------- 화면 ---------- */

function WatchlistBody() {
  const [items, setItems] = useState(null) // null: 불러오는 중
  const [trends, setTrends] = useState({}) // 종목코드 → 최근 1개월 비교 한 줄
  const [opinion, setOpinion] = useState(null) // 애널리스트 의견 팝업을 연 종목
  const [loadError, setLoadError] = useState(null)
  const [message, setMessage] = useState(null) // 등록·삭제 실패 안내
  const [busy, setBusy] = useState(false)
  const inputRef = useRef(null)

  useEffect(() => {
    api
      .watchlist()
      .then((d) => setItems(d.items))
      .catch((e) => setLoadError(e.message))
  }, [])

  // 등록 종목이 바뀌면 비교 한 줄을 다시 불러옴. 실패하면 비교 한 줄만 표시하지 않음
  const count = items?.length ?? 0
  useEffect(() => {
    if (!count) return undefined
    let alive = true
    api
      .watchlistSectorTrends()
      .then((d) => alive && setTrends(Object.fromEntries(d.items.map((s) => [s.code, trendLine(s)]))))
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [count])

  const quotes = useQuote(api.watchlistQuotes, items?.map((s) => s.code).join(), isMarketOpen)

  // 등록 종목이 없으면 검색창에 포커스
  useEffect(() => {
    if (items && count === 0) inputRef.current?.focus()
  }, [items, count])

  if (loadError) return <ErrorState message={loadError} />
  if (!items) return <Loading />

  async function add(stock) {
    setMessage(null)
    setBusy(true)
    try {
      const item = await api.addWatchlist(stock.code)
      setItems((list) => [...list, item])
      return true
    } catch (e) {
      setMessage(e.message)
      return false
    } finally {
      setBusy(false)
    }
  }

  async function remove(stock) {
    setMessage(null)
    setBusy(true)
    try {
      await api.removeWatchlist(stock.code)
      setItems((list) => list.filter((s) => s.code !== stock.code))
    } catch (e) {
      setMessage(e.message)
    } finally {
      setBusy(false)
    }
  }

  const registered = new Set(items.map((s) => s.code))

  return (
    <>
      {count > 0 && <ReportEntry count={count} />}
      <div className="stack">
        <StockSearch
          inputRef={inputRef}
          registered={registered}
          full={items.length >= WATCHLIST_LIMIT}
          onPick={add}
        />
        {message && (
          <p className="notice warn small" role="alert">
            {message}
          </p>
        )}
      </div>

      <section className="section" aria-labelledby="watch-list-title">
        <div className="section-head">
          <h2 id="watch-list-title" className="section-title">
            등록한 종목
          </h2>
          <span className="small muted nowrap">
            {items.length} / {WATCHLIST_LIMIT}종목
          </span>
        </div>
        {count > 0 && <QuoteStatus {...quotes} />}
        {items.length === 0 ? (
          <p className="notice">관심 종목을 등록하면 현재가, 종합 리포트, 최근 1개월 비교, 애널리스트 의견을 볼 수 있어요</p>
        ) : (
          <ul className="list">
            {items.map((s) => (
              <WatchRow
                key={s.code}
                stock={s}
                quote={quotes.data?.[s.code]}
                trend={trends[s.code]}
                onRemove={remove}
                onOpinion={setOpinion}
                busy={busy}
              />
            ))}
          </ul>
        )}
      </section>

      <p className="small muted">관심 종목은 현재가, 종합 리포트, 최근 1개월 비교, 애널리스트 의견 보기에만 쓰여요. 보유 수량과 금액은 받지 않아요</p>
      {opinion && <AnalystStockModal stock={opinion} onClose={() => setOpinion(null)} />}
    </>
  )
}

export default function WatchlistPage() {
  return (
    <section className="page">
      <h1 className="page-title">관심 종목</h1>
      <RequireLogin title="관심 종목">
        <WatchlistBody />
      </RequireLogin>
    </section>
  )
}
