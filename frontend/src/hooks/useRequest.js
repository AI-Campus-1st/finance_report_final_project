// 화면에 필요한 조회 1건: { data, error, reload }. 둘 다 null이면 불러오는 중
// - key가 바뀌면 다시 조회. 그 사이 늦게 온 이전 응답은 버림
import { useCallback, useEffect, useRef, useState } from 'react'

export default function useRequest(load, key = '') {
  const [state, setState] = useState({ data: null, error: null })
  const [attempt, setAttempt] = useState(0)
  const loadRef = useRef(load)
  loadRef.current = load

  useEffect(() => {
    let ignore = false
    setState({ data: null, error: null })
    loadRef.current().then(
      (data) => ignore || setState({ data, error: null }),
      (error) => ignore || setState({ data: null, error }),
    )
    return () => {
      ignore = true
    }
  }, [key, attempt])

  const reload = useCallback(() => setAttempt((n) => n + 1), [])
  return { ...state, reload }
}
