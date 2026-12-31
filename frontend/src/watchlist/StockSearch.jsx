// 종목 검색 (WAT-01, docs/spec/functions.md 4-4)
// - 입력창을 누르면 등록할 수 있는 전체 종목을 시가총액 큰 순으로 표시. 입력하면 종목명이나 코드가 일치하는 종목만 표시
// - 목록을 아래로 내리면 다음 종목을 이어서 불러옴 (서버가 한 번에 50개씩 응답)
// - 종목을 누르면 바로 등록하고 목록을 닫음. 이미 등록한 종목은 "등록됨"
// - 바깥을 누르거나 Esc, 초점이 벗어나면 닫힘. 화면을 열 때 자동으로 받는 포커스로는 열리지 않음
import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import useDebounced from '../hooks/useDebounced.js'

const SEARCH_DELAY_MS = 300
const LOAD_MORE_PX = 200 // 목록 끝까지 이만큼 남으면 다음 종목을 불러옴
const NO_MATCH = '일치하는 종목이 없어요. 종목명이나 6자리 코드를 확인해 주세요'
const LOAD_FAILED = '종목을 불러오지 못했어요. 잠시 후 다시 시도해 주세요'

export default function StockSearch({ inputRef, registered, full, onPick }) {
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [found, setFound] = useState(null) // { q, items, total }. null: 불러오기 전
  const [failed, setFailed] = useState(false)
  const boxRef = useRef(null)
  const listRef = useRef(null)
  const loadingMore = useRef(false)
  const q = useDebounced(query.trim(), SEARCH_DELAY_MS)

  useEffect(() => {
    if (!open || found?.q === q) return undefined
    let alive = true
    setFailed(false)
    api
      .searchStocks(q)
      .then((d) => {
        if (!alive) return
        setFound({ q, ...d })
        listRef.current?.scrollTo(0, 0)
      })
      .catch(() => {
        if (!alive) return
        setFound(null)
        setFailed(true)
      })
    return () => {
      alive = false
    }
    // found는 같은 검색어를 다시 불러오지 않기 위해서만 확인
  }, [open, q])

  useEffect(() => {
    if (!open) return undefined
    function onPointerDown(e) {
      if (!boxRef.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [open])

  function loadMore(e) {
    const { scrollHeight, scrollTop, clientHeight } = e.currentTarget
    if (loadingMore.current || found.items.length >= found.total) return
    if (scrollHeight - scrollTop - clientHeight > LOAD_MORE_PX) return
    loadingMore.current = true
    const offset = found.items.length
    api
      .searchStocks(found.q, offset)
      // 기다리는 사이 검색어가 바뀌었으면 버림
      .then((d) => setFound((now) => (now?.q === found.q && now.items.length === offset ? { ...now, items: [...now.items, ...d.items] } : now)))
      .catch(() => {}) // 다시 내리면 재시도
      .finally(() => {
        loadingMore.current = false
      })
  }

  function onKeyDown(e) {
    if (e.key === 'ArrowDown' && e.target === inputRef.current) {
      e.preventDefault()
      setOpen(true)
    }
    if (e.key === 'Escape' && open) {
      e.preventDefault() // 입력한 글자는 지우지 않고 목록만 닫음
      inputRef.current.focus()
      setOpen(false)
    }
  }

  async function pick(e, stock) {
    if (e.detail === 0) inputRef.current.focus() // 키보드로 골랐으면 사라지는 목록 대신 입력창으로 초점 이동
    setOpen(false)
    if (await onPick(stock)) setQuery('')
  }

  return (
    <div
      ref={boxRef}
      className="stock-search"
      onKeyDown={onKeyDown}
      onBlur={(e) => e.relatedTarget && !boxRef.current.contains(e.relatedTarget) && setOpen(false)}
    >
      <input
        ref={inputRef}
        type="search"
        value={query}
        onClick={() => setOpen(true)}
        onChange={(e) => {
          setQuery(e.target.value)
          setOpen(true)
        }}
        placeholder="종목명 또는 6자리 코드"
        aria-label="종목 검색"
        autoComplete="off"
        maxLength={30}
        disabled={full}
      />
      {full && <p className="small muted">최대 30종목까지 등록할 수 있어요</p>}
      {open && !full && (
        <div className="stock-results">
          <p className="small muted" role="status">
            {failed
              ? LOAD_FAILED
              : !found
                ? '종목을 불러오고 있어요'
                : found.total === 0
                  ? NO_MATCH
                  : `${found.q ? '검색 결과' : '전체'} ${found.total.toLocaleString()}종목, 시가총액 큰 순`}
          </p>
          {found?.items.length > 0 && (
            <ul ref={listRef} aria-label={found.q ? '검색 결과' : '전체 종목'} onScroll={loadMore}>
              {found.items.map((s) => {
                const done = registered.has(s.code)
                return (
                  <li key={s.code}>
                    <button type="button" className="stock-result" disabled={done} onClick={(e) => pick(e, s)}>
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
      )}
    </div>
  )
}
