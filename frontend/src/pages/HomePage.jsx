// 홈 (첫 화면): 오늘의 리포트와 관심 업종 카드. 조회와 표시는 reports/ReportCards.jsx가 처리
import { useAuth } from '../auth.jsx'
import ReportCards from '../reports/ReportCards.jsx'

export default function HomePage() {
  const { isLoggedIn } = useAuth()
  return (
    <section className="page">
      <h1 className="visually-hidden">홈</h1>
      <ReportCards isLoggedIn={isLoggedIn} />
    </section>
  )
}
