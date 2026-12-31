// 새 버전 반영 (COM-01): 새 버전이 준비된 뒤 다른 화면으로 옮기면 옮긴 주소에서 새로고침
// - 한 화면에 머무는 동안에는 새로고침하지 않음. layout/UpdateNotice.jsx가 안내 표시
// - hold가 true이면 다음에 화면을 옮길 때까지 미룸 (새로고침하면 사라지는 내용이 있을 때)
// - reloading이 true인 동안에는 옮긴 화면을 그리지 않아 같은 요청을 두 번 보내지 않음
import { useEffect, useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import { useLocation } from 'react-router-dom'
import { checkForUpdate, isUpdateReady, subscribeUpdate } from '../appUpdate.js'

export default function useAppUpdate(hold) {
  const ready = useSyncExternalStore(subscribeUpdate, isUpdateReady)
  const { pathname } = useLocation()
  const shownPath = useRef(pathname)
  const reloading = ready && !hold && pathname !== shownPath.current

  useLayoutEffect(() => {
    if (reloading) window.location.reload()
    else shownPath.current = pathname
  }, [reloading, pathname])

  useEffect(checkForUpdate, [pathname])

  return { ready, reloading }
}
