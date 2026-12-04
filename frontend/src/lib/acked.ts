// 실패 알림 읽음 표시 (유저 저장소). 오류 알림 X를 누르면 여기에 쌓이고,
// 쌓인 작업은 헤더 알약에서 빠진다. 새로고침해도 유지 (최대 200개).
const KEY = 'pdfbrief.ackedJobs'
const CAP = 200

type Store = Pick<Storage, 'getItem' | 'setItem'>

function store(): Store | null {
  try {
    if (typeof localStorage !== 'undefined') return localStorage
  } catch { /* 접근 불가 환경 */ }
  return null
}

export function loadAcked(s: Store | null = store()): Set<string> {
  try {
    const raw = s?.getItem(KEY)
    if (!raw) return new Set()
    const arr: unknown = JSON.parse(raw)
    if (!Array.isArray(arr)) return new Set()
    return new Set(arr.filter((x): x is string => typeof x === 'string'))
  } catch {
    return new Set()
  }
}

export function saveAcked(ids: Set<string> | string[], s: Store | null = store()): void {
  try {
    s?.setItem(KEY, JSON.stringify([...ids].slice(-CAP)))
  } catch { /* 저장 실패 무시 (화면 동작은 계속) */ }
}
