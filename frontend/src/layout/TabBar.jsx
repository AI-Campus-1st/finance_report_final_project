// 주요 메뉴 (COM-01): [홈] [산업군] [캘린더] [관심 종목]
// - 데스크톱은 헤더 가운데, 1039px 이하는 헤더 둘째 줄 (같은 HTML, 위치는 styles.css에서만 바뀜)
// - 메뉴가 화면 폭을 넘으면 현재 메뉴가 보이도록 가로 위치를 맞춤
// - NavLink가 현재 주소와 비교해 현재 메뉴에 aria-current="page"를 붙임 (CSS로 강조)
// - 비로그인 시 로그인이 필요한 메뉴에 잠금 아이콘과 "로그인하면 열려요" 안내
import { useEffect, useRef } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useAuth } from '../auth.jsx'
import { IconLock } from '../components/icons.jsx'

const TABS = [
  { to: '/home', label: '홈', open: true },
  { to: '/sectors', label: '산업군', open: true },
  { to: '/calendar', label: '캘린더', open: true },
  { to: '/watchlist', label: '관심 종목' },
]
const LOCK_MESSAGE = '로그인하면 열려요'

export default function TabBar() {
  const { isLoggedIn } = useAuth()
  const { pathname } = useLocation()
  const navRef = useRef(null)

  useEffect(() => {
    const nav = navRef.current
    const current = nav.querySelector('[aria-current="page"]')
    if (current) nav.scrollLeft = current.offsetLeft - (nav.clientWidth - current.offsetWidth) / 2
  }, [pathname])

  return (
    <nav ref={navRef} className="nav" aria-label="주요 메뉴">
      {TABS.map(({ to, label, open }) => {
        const locked = !open && !isLoggedIn
        return (
          <NavLink key={to} to={to} title={locked ? LOCK_MESSAGE : undefined}>
            {label}
            {locked && (
              <>
                <IconLock />
                <span className="visually-hidden">({LOCK_MESSAGE})</span>
              </>
            )}
          </NavLink>
        )
      })}
    </nav>
  )
}
