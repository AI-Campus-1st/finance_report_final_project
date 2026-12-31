// 실시간 시세 조회와 자동 갱신: { data, error, reload }. 종목 리포트(RPT-06)와 관심 종목 목록(WAT-01)에서 사용
// - 장 중(isOpen)에는 10초, 그 밖에는 60초마다 다시 조회. 보고 있지 않은 탭은 조회하지 않음
// - key가 비어 있으면 조회하지 않고 값을 비움. 갱신에 실패하거나 key가 바뀌는 동안에는 마지막으로 받은 값 유지
import { useCallback, useEffect, useRef, useState } from 'react'

const OPEN_MS = 10_000 // 서버(backend/app/stock_quote.py)의 유효 시간과 같은 값
const CLOSED_MS = 60_000

export default function useQuote(request, key, isOpen) {
  const [state, setState] = useState({ data: null, error: null })
  const [attempt, setAttempt] = useState(0)
  const latest = useRef()
  latest.current = { request, isOpen }

  useEffect(() => {
    setState((s) => ({ data: key ? s.data : null, error: null }))
    if (!key) return undefined
    let ignore = false
    let timer
    async function load() {
      let delay = OPEN_MS
      if (!document.hidden) {
        try {
          const data = await latest.current.request()
          if (ignore) return
          setState({ data, error: null })
          if (!latest.current.isOpen(data)) delay = CLOSED_MS
        } catch (error) {
          if (ignore) return
          setState((s) => ({ ...s, error }))
          if (error.status < 500) return // 로그인이 풀린 경우 등은 다시 조회해도 같음
        }
      }
      timer = setTimeout(load, delay)
    }
    load()
    return () => {
      ignore = true
      clearTimeout(timer)
    }
  }, [key, attempt])

  const reload = useCallback(() => setAttempt((n) => n + 1), [])
  return { ...state, reload }
}
