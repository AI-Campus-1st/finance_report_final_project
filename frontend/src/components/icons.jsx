// 메뉴·버튼 아이콘 (선 아이콘, 글자색을 따라감)
const base = {
  width: 24,
  height: 24,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.8,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
}

// 비밀번호 보기·숨기기
export function IconEye(props) {
  return (
    <svg {...base} {...props}>
      <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  )
}

export function IconEyeOff(props) {
  return (
    <svg {...base} {...props}>
      <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" />
      <circle cx="12" cy="12" r="3" />
      <path d="M4 4l16 16" />
    </svg>
  )
}

export function IconLock(props) {
  return (
    <svg {...base} width={14} height={14} {...props}>
      <rect x="5" y="11" width="14" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  )
}

export function IconChat(props) {
  return (
    <svg {...base} {...props}>
      {/* 말풍선: 중심 (12, 12), 반지름 9인 원 + 왼쪽 아래 꼬리. 점 3개도 같은 중심에 맞춤 */}
      <path d="M7.9 20A9 9 0 1 0 4 16.1L2.5 21.5z" />
      <path d="M8 12h.01M12 12h.01M16 12h.01" strokeWidth={2.6} />
    </svg>
  )
}

export function IconSettings(props) {
  return (
    <svg {...base} {...props}>
      {/* 톱니바퀴: 중심 (12, 12), 톱니 8개(바깥 반지름 10, 안쪽 7.4) + 가운데 구멍 */}
      <path d="M10.59 2.1L13.41 2.1L13.84 4.83L15.77 5.63L18 4L20 6L18.37 8.23L19.17 10.16L21.9 10.59L21.9 13.41L19.17 13.84L18.37 15.77L20 18L18 20L15.77 18.37L13.84 19.17L13.41 21.9L10.59 21.9L10.16 19.17L8.23 18.37L6 20L4 18L5.63 15.77L4.83 13.84L2.1 13.41L2.1 10.59L4.83 10.16L5.63 8.23L4 6L6 4L8.23 5.63L10.16 4.83Z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  )
}

export function IconClose(props) {
  return (
    <svg {...base} {...props}>
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  )
}

// 삭제 (휴지통)
export function IconTrash(props) {
  return (
    <svg {...base} width={20} height={20} {...props}>
      <path d="M4 7h16M9 7V4.5h6V7M6 7l1 13h10l1-13M10 11v5.5M14 11v5.5" />
    </svg>
  )
}

// 차트 종류: 선, 캔들
export function IconLineChart(props) {
  return (
    <svg {...base} width={20} height={20} {...props}>
      <path d="M3 17l5.5-6.5 4.5 4L21 6" />
    </svg>
  )
}

export function IconCandleChart(props) {
  return (
    <svg {...base} width={20} height={20} {...props}>
      <rect x="4.5" y="8" width="5" height="8" rx="1" />
      <rect x="14.5" y="6" width="5" height="8" rx="1" />
      <path d="M7 4v4M7 16v4M17 3v3M17 14v5" />
    </svg>
  )
}

// 즐겨찾기에 추가, 추가한 상태
export function IconPlus(props) {
  return (
    <svg {...base} width={20} height={20} {...props}>
      <path d="M12 5v14M5 12h14" />
    </svg>
  )
}

export function IconCheck(props) {
  return (
    <svg {...base} width={20} height={20} strokeWidth={2.4} {...props}>
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  )
}

// 관심 종목의 일정. 작게 쓰므로 안을 채움
export function IconStar(props) {
  return (
    <svg {...base} width={12} height={12} fill="currentColor" {...props}>
      <path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-2.9-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z" />
    </svg>
  )
}

// 뒤로가기의 왼쪽 꺾쇠
export function IconBack(props) {
  return (
    <svg {...base} width={18} height={18} {...props}>
      <path d="M15 5l-7 7 7 7" />
    </svg>
  )
}

// 이동하거나 여는 줄의 오른쪽 꺾쇠
export function IconChevron(props) {
  return (
    <svg {...base} width={18} height={18} className="icon-chevron" {...props}>
      <path d="M9 5l7 7-7 7" />
    </svg>
  )
}
