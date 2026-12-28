// SCR-00-E04 주요 메뉴: [홈] [애널리스트] [관심 종목]
// - 데스크톱은 헤더 안 가로 메뉴, 모바일은 화면 아래 탭 (모양은 styles.css에서만 바뀜)
// - 모바일에서는 [홈]을 가운데에 배치하고 검은 원으로 다른 탭보다 크게 표시 (main: true → CSS .tab-home)
// - NavLink가 현재 주소와 비교해 현재 탭에 aria-current="page"를 붙임 (CSS로 강조)
// - 비로그인 시 홈 외 탭에 잠금 아이콘과 "로그인하면 열려요" 안내
import { NavLink } from 'react-router-dom'
import { useAuth } from '../auth.jsx'
import { IconHome, IconLock, IconReport, IconStar } from '../components/icons.jsx'

const TABS = [
  { to: '/home', label: '홈', Icon: IconHome, main: true },
  { to: '/analyst', label: '애널리스트', Icon: IconReport },
  { to: '/watchlist', label: '관심 종목', Icon: IconStar },
]
const LOCK_MESSAGE = '로그인하면 열려요'

export default function TabBar() {
  const { isLoggedIn } = useAuth()

  return (
    <nav className="tabbar" aria-label="주요 메뉴">
      {TABS.map(({ to, label, Icon, main }) => {
        const locked = !main && !isLoggedIn
        return (
          <NavLink key={to} to={to} className={main ? 'tab tab-home' : 'tab'} title={locked ? LOCK_MESSAGE : undefined}>
            <span className="tab-icon">
              <Icon />
              {locked && (
                <span className="tab-lock">
                  <IconLock />
                </span>
              )}
            </span>
            <span>{label}</span>
            {locked && <span className="visually-hidden">({LOCK_MESSAGE})</span>}
          </NavLink>
        )
      })}
    </nav>
  )
}
