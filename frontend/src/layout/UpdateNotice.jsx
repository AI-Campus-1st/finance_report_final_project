// 새 버전 안내 (COM-01): 화면 왼쪽 아래에 "새 버전이 있어요"와 [새로고침]
// - 화면을 옮기면 자동으로 바뀌므로(hooks/useAppUpdate.js) 한 화면에 머무는 사용자를 위한 안내
// - role="status": 안내가 나타날 때 화면 낭독기가 읽도록 빈 영역을 먼저 둠
export default function UpdateNotice({ ready }) {
  return (
    <div role="status">
      {ready && (
        <div className="update-notice">
          <span>새 버전이 있어요</span>
          <button type="button" className="small-button" onClick={() => window.location.reload()}>
            새로고침
          </button>
        </div>
      )}
    </div>
  )
}
