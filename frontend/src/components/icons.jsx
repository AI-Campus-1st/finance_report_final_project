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

// 서비스 로고: 검은 둥근 사각형 + 흰 막대 3개 (앱 아이콘 public/icons/*.png와 같은 모양)
export function Logo({ size = 32 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="var(--primary)" />
      <g fill="var(--on-primary)">
        <rect x="8" y="14" width="4" height="10" rx="1" />
        <rect x="14" y="8" width="4" height="16" rx="1" />
        <rect x="20" y="11" width="4" height="13" rx="1" />
      </g>
    </svg>
  )
}

export function IconUser(props) {
  return (
    <svg {...base} {...props}>
      <circle cx="12" cy="8" r="4" />
      <path d="M4.5 20.5a7.5 7.5 0 0 1 15 0" />
    </svg>
  )
}

export function IconHome(props) {
  return (
    <svg {...base} {...props}>
      <path d="M3 11.5L12 4l9 7.5" />
      <path d="M5.5 9.5V20h13V9.5" />
      <path d="M10 20v-5.5h4V20" />
    </svg>
  )
}

// 리포트: 종이와 막대그래프
export function IconReport(props) {
  return (
    <svg {...base} {...props}>
      <path d="M6 3h8l4 4v14H6z" />
      <path d="M9.5 17v-3M12 17v-6M14.5 17v-4" />
    </svg>
  )
}

export function IconStar(props) {
  return (
    <svg {...base} {...props}>
      <path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" />
    </svg>
  )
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
