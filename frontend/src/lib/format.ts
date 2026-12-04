import type { DocumentDetail } from '../api/types'

/** SCR-03 문서 정보 한 줄: 파일명 · 페이지 수 · OCR 사용 여부 · 사용 모델 */
export function docInfoLine(d: DocumentDetail): string {
  const llm = d.llm === 'openai' ? 'ChatGPT' : '로컬 모델'      // openai: v0.15 이전에 저장된 요약 표시용
  const conv = d.file_type === 'hwp' ? 'HWP 변환' : d.file_type === 'office' ? 'Office 변환' : null
  const how = conv ? (d.ocr_used ? `${conv} · OCR 사용` : conv) : d.ocr_used ? 'OCR 사용' : '텍스트 추출'
  return [d.file_name, `${d.page_count}쪽`, how,
    d.llm_model ? `${llm}(${d.llm_model})` : null].filter(Boolean).join(' · ')
}

/** '2026-12-02T14:31:05+09:00' → '12-02 14:31' (목록의 업로드·요약 시각, 서버가 이 PC 현지 시각으로 줌) */
export function shortTime(iso: string | null | undefined): string {
  return iso ? iso.slice(5, 16).replace('T', ' ') : '-'
}

/** 작업 생성 시각(초) → 'MM-DD HH:MM' (목록의 업로드 시각과 같은 모양).
 *  같은 이름 파일이 여러 개일 때 알약 항목을 구분하는 용도. */
export function jobTime(createdAt: number): string {
  const d = new Date(createdAt * 1000)
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${mm}-${dd} ${hh}:${mi}`
}
