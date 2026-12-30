// 상태·예외 화면 공통 구성요소 (COM-04, docs/spec/functions.md 4-6)
// - Loading: 뼈대 화면, Empty: 결과 없음, Locked: 잠금과 열리는 조건
// - ErrorState: 오류와 다시 시도, Offline: 연결 안내와 다시 시도

export function Loading({ lines = 3, label = '불러오는 중이에요' }) {
  return (
    <div className="skeleton" role="status" aria-label={label}>
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} style={{ width: `${90 - i * 15}%` }} />
      ))}
    </div>
  )
}

export function Empty({ title, hint, action }) {
  return (
    <div className="state">
      <p className="state-title">{title}</p>
      {hint && <p className="muted small">{hint}</p>}
      {action}
    </div>
  )
}

export function Locked({ title, condition, action }) {
  return (
    <div className="state">
      <p className="state-title">{title}</p>
      {condition && <p className="muted small">{condition}</p>}
      {action}
    </div>
  )
}

export function ErrorState({ message = '잠시 후 다시 시도해 주세요', onRetry }) {
  return (
    <div className="state" role="alert">
      <p className="state-title">문제가 생겼어요</p>
      <p className="muted small">{message}</p>
      {onRetry && (
        <button type="button" className="primary" onClick={onRetry}>
          다시 시도
        </button>
      )}
    </div>
  )
}

export function Offline() {
  return (
    <div className="state" role="alert">
      <p className="state-title">인터넷 연결을 확인해 주세요</p>
      <p className="muted small">연결되면 다시 볼 수 있어요</p>
      <button type="button" className="primary" onClick={() => window.location.reload()}>
        다시 시도
      </button>
    </div>
  )
}
