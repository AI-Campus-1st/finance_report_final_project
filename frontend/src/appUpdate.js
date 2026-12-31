// 새 버전 확인 (COM-01): 서비스 워커를 등록하고, 새 버전을 다 내려받으면 화면에 알림
// - 서비스 워커가 저장해 둔 화면을 먼저 보여 주므로, 배포한 뒤 처음 연 화면은 이전 버전. 새로고침해야 새 버전으로 바뀜
// - 확인 시점: 화면을 연 뒤 5분마다, 다른 탭에서 돌아올 때, 화면을 옮길 때. 앞의 확인에서 1분이 지나야 다시 확인
// - 새로고침하는 시점은 hooks/useAppUpdate.js에서 정함
const CHECK_MS = 5 * 60 * 1000
const MIN_GAP_MS = 60 * 1000

let registration = null
let checkedAt = 0
let ready = false
const listeners = new Set()

export const isUpdateReady = () => ready

export function subscribeUpdate(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function checkForUpdate() {
  if (!registration || document.hidden || Date.now() - checkedAt < MIN_GAP_MS) return
  checkedAt = Date.now()
  registration.update().catch(() => {}) // 오프라인이거나 배포 중이면 다음에 다시 확인
}

export async function watchForUpdate() {
  // 개발 서버에는 서비스 워커가 없음
  if (!import.meta.env.PROD || !('serviceWorker' in navigator)) return
  const sw = navigator.serviceWorker
  let installed = Boolean(sw.controller)
  // 새 서비스 워커는 파일을 모두 저장한 뒤 바로 이 화면을 맡음 (vite.config.js의 skipWaiting, clientsClaim)
  sw.addEventListener('controllerchange', () => {
    // 처음 방문해 서비스 워커가 처음 설치된 때는 새 버전이 아님
    if (installed) {
      ready = true
      listeners.forEach((listener) => listener())
    }
    installed = true
  })
  try {
    // 강제 새로고침한 화면은 서비스 워커가 있어도 controller가 비어 있음
    if ((await sw.getRegistration())?.active) installed = true
    registration = await sw.register('/sw.js')
  } catch {
    return // 서비스 워커를 쓸 수 없는 브라우저 설정. 앱은 그대로 동작
  }
  checkedAt = Date.now() // 등록할 때 브라우저가 한 번 확인함
  setInterval(checkForUpdate, CHECK_MS)
  document.addEventListener('visibilitychange', checkForUpdate)
}
