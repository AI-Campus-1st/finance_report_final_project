// 산업군 즐겨찾기 (RPT-04): 회원이 추가한 산업군과 추가·삭제 버튼. 산업군 목록과 산업군 1개 화면에서 사용
// - GET /api/me/sector-folder, PUT·DELETE /api/me/sector-folder/{산업군 이름}. 로그인 사용자만
// - 홈의 관심 업종(ACC-03)과 별개. 즐겨찾기에 추가해도 홈 카드는 바뀌지 않음
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import { IconCheck, IconPlus } from '../components/icons.jsx'
import useRequest from '../hooks/useRequest.js'
import { useToast } from '../toast.jsx'

// has(이름): 즐겨찾기에 추가한 산업군인지. ready가 false면 아직 모르는 상태라 버튼을 누를 수 없음
export function useSectorFolder() {
  const { isLoggedIn } = useAuth()
  const { showToast } = useToast()
  const { data, error, reload } = useRequest(() => (isLoggedIn ? api.sectorFolder() : Promise.resolve([])), String(isLoggedIn))
  const [changed, setChanged] = useState({}) // 불러온 뒤 추가하거나 삭제한 산업군: 이름 → 추가했는지
  const [saving, setSaving] = useState(null)

  const has = (name) => changed[name] ?? data?.includes(name) ?? false

  async function toggle(name) {
    const next = !has(name)
    setSaving(name)
    try {
      await (next ? api.addToSectorFolder(name) : api.removeFromSectorFolder(name))
      setChanged((c) => ({ ...c, [name]: next }))
      showToast(next ? '즐겨찾기에 추가했어요' : '즐겨찾기에서 삭제했어요')
    } catch (e) {
      showToast(e.message)
    } finally {
      setSaving(null)
    }
  }

  return { ready: data != null, error, reload, has, toggle, saving }
}

// 비로그인이면 같은 자리에서 로그인 화면으로 이동
export function FolderButton({ name, folder }) {
  const { isLoggedIn } = useAuth()
  if (!isLoggedIn) {
    return (
      <Link
        to="/account?auth=login"
        className="button icon-button folder-button"
        aria-label={`로그인하고 ${name} 즐겨찾기에 추가`}
        title="로그인하고 즐겨찾기에 추가"
      >
        <IconPlus />
      </Link>
    )
  }
  const added = folder.has(name)
  const label = added ? '즐겨찾기에서 삭제' : '즐겨찾기에 추가'
  return (
    <button
      type="button"
      className={added ? 'icon-button folder-button is-added' : 'icon-button folder-button'}
      aria-label={`${name} ${label}`}
      title={label}
      disabled={!folder.ready || folder.saving === name}
      onClick={() => folder.toggle(name)}
    >
      {added ? <IconCheck /> : <IconPlus />}
    </button>
  )
}
