// 로그인 상태 공유 (React Context)
// - 앱을 열 때와 AUTH_EVENT(로그인 풀림, 새 비밀번호 설정 필요)가 올 때 계정 정보(GET /api/me/account)로 확인
// - 첫 확인이 끝나기 전에는 화면을 그리지 않음 (비로그인 화면이 잠깐 보였다 바뀌지 않도록)
// - 계정 정보를 불러오지 못하면(백엔드 꺼짐 등) 비로그인으로 표시
// - mustChangePassword: 임시 비밀번호로 로그인해 새 비밀번호(POP-08)를 정해야 하는 상태
// - sectorRequired: 관심 업종을 아직 고르지 않은 회원 (가입 직후 등). 고를 때까지 POP-12를 닫을 수 없게 표시
// - user.joinedOn: 가입일 ('YYYY-MM-DD', 한국 시간 기준). 로그인·가입 직후에는 계정 정보를 다시 받아 채움
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { AUTH_EVENT, api } from './api.js'

const AuthContext = createContext(null)
const GUEST = { nickname: null, joinedOn: null, mustChangePassword: false, sectorRequired: false }

export function AuthProvider({ children }) {
  // account: null이면 아직 확인 전
  const [account, setAccount] = useState(null)

  const refresh = useCallback(() => {
    api
      .account()
      .catch(() => ({ logged_in: false }))
      .then((a) => {
        setAccount(
          a.logged_in
            ? {
                nickname: a.nickname,
                joinedOn: a.joined_on,
                mustChangePassword: a.must_change_password,
                sectorRequired: Boolean(a.sector_required),
              }
            : GUEST,
        )
      })
  }, [])

  useEffect(() => {
    refresh()
    window.addEventListener(AUTH_EVENT, refresh)
    return () => window.removeEventListener(AUTH_EVENT, refresh)
  }, [refresh])

  const nickname = account?.nickname ?? null
  const joinedOn = account?.joinedOn ?? null
  const mustChangePassword = Boolean(account?.mustChangePassword)
  const sectorRequired = Boolean(account?.sectorRequired)

  const value = useMemo(() => {
    return {
      user: nickname ? { nickname, joinedOn } : null,
      isLoggedIn: Boolean(nickname),
      mustChangePassword,
      sectorRequired,
      // 로그인·가입 성공 후 호출 (세션 쿠키는 서버 응답으로 이미 저장됨)
      // - 로그인 응답에는 가입일·업종 선택 여부가 없어 계정 정보를 한 번 더 받아 채움 (실패하면 비워 둠)
      logIn(name, mustChange = false) {
        setAccount({ nickname: name, joinedOn: null, mustChangePassword: mustChange, sectorRequired: false })
        api
          .account()
          .then((a) => {
            if (a.logged_in)
              setAccount((prev) =>
                prev?.nickname === a.nickname
                  ? { ...prev, joinedOn: a.joined_on, sectorRequired: Boolean(a.sector_required) }
                  : prev,
              )
          })
          .catch(() => {})
      },
      // 새 비밀번호(POP-08) 저장 후 호출
      passwordChanged() {
        setAccount((a) => (a ? { ...a, mustChangePassword: false } : a))
      },
      // 관심 업종(POP-12)을 고른 뒤 호출
      sectorChosen() {
        setAccount((a) => (a ? { ...a, sectorRequired: false } : a))
      },
      // 로그아웃·탈퇴 후 비로그인으로 전환
      logOut() {
        setAccount(GUEST)
      },
    }
  }, [nickname, joinedOn, mustChangePassword, sectorRequired])

  if (account === null) return null
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  return useContext(AuthContext)
}
