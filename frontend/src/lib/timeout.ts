// 완료 대기 타임아웃 (ms). 기본은 호출자가 계산한 값.
// 테스트용: localStorage 'pdfbrief.waitS' 초가 있으면 모든 대기를 그걸로 고정.
// 브라우저 콘솔에서 localStorage.setItem('pdfbrief.waitS', '5') 후 새로고침 → 5초 타임아웃.
// 지우면 정상으로 복귀: localStorage.removeItem('pdfbrief.waitS')
export function testWaitMs(
  store: Pick<Storage, 'getItem'> | null | undefined = defaultStore(),
): number | null {
  try {
    const v = Number(store?.getItem('pdfbrief.waitS'))
    return Number.isFinite(v) && v > 0 ? v * 1000 : null
  } catch {
    return null
  }
}

function defaultStore(): Pick<Storage, 'getItem'> | null {
  try {
    if (typeof localStorage !== 'undefined') return localStorage
  } catch { /* 접근 불가 환경 */ }
  return null
}
