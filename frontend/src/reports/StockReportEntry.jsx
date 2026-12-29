import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'
import RequireLogin from '../pages/RequireLogin.jsx'

export default function StockReportEntry() {
  const { code } = useParams()
  const navigate = useNavigate()
  const [error, setError] = useState(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const deadline = Date.now() + 45000
    let timer
    setError(null)

    async function open() {
      try {
        const { report_id: reportId } = await api.openStockReport(code, controller.signal)
        if (controller.signal.aborted) return
        if (reportId !== null) {
          navigate('/reports/' + reportId, { replace: true })
        } else if (Date.now() < deadline) {
          timer = setTimeout(open, 2000)
        } else {
          setError(new Error('리포트 생성이 지연되고 있어요. 잠시 후 다시 시도해 주세요'))
        }
      } catch (error) {
        if (!controller.signal.aborted) setError(error)
      }
    }

    open()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [code, attempt, navigate])

  if (error?.status === 401) return <RequireLogin title="종목 리포트" />
  if (error?.status === 404) {
    return <Empty title="이 종목의 기준 시세가 없어요" action={<Link to="/watchlist">관심 종목으로 가기</Link>} />
  }
  if (error) return <ErrorState message={error.message} onRetry={() => setAttempt((n) => n + 1)} />
  return <Loading lines={4} label="종목 리포트를 준비하는 중이에요" />
}
