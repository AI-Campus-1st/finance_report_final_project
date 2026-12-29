// 공통 모달 틀: 어두운 배경 + 가운데 상자 (639px 이하는 아래에서 올라오는 시트)
// - onClose가 있으면 [닫기] 버튼, 배경 누르기, Esc 키로 닫힘
// - onClose가 없으면 닫을 방법이 없음 (POP-08처럼 저장 전에는 다른 화면을 쓸 수 없는 모달)
// - 초점: 열리면 첫 입력 요소(없으면 첫 버튼)로 이동, Tab은 모달 안에서만 이동, 닫으면 열었던 버튼으로 복귀
//   - 용어 풀이(.term-tip-term)는 초점을 받으면 풀이가 열리므로 처음 초점 대상에서 제외
import { useEffect, useRef } from 'react'
import { IconClose } from './icons.jsx'

const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled)'

export default function Modal({ title, onClose, children, className = '' }) {
  const boxRef = useRef(null)

  useEffect(() => {
    const opener = document.activeElement
    const box = boxRef.current
    const first =
      box.querySelector('input, textarea, select') ??
      box.querySelector('button:not(.modal-close, .term-tip-term, :disabled)') ??
      box
    first.focus()
    return () => opener?.focus?.()
  }, [])

  function keepFocusInside(e) {
    if (e.key !== 'Tab') return
    const items = boxRef.current.querySelectorAll(FOCUSABLE)
    if (!items.length) return
    const edge = e.shiftKey ? items[0] : items[items.length - 1]
    if (document.activeElement !== edge && document.activeElement !== boxRef.current) return
    e.preventDefault()
    ;(e.shiftKey ? items[items.length - 1] : items[0]).focus()
  }

  useEffect(() => {
    if (!onClose) return undefined
    function onKey(e) {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        ref={boxRef}
        className={`modal ${className}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onKeyDown={keepFocusInside}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="modal-title">{title}</h2>
        {onClose && (
          <button type="button" className="icon-button modal-close" onClick={onClose} aria-label="닫기">
            <IconClose />
          </button>
        )}
        {children}
      </div>
    </div>
  )
}
