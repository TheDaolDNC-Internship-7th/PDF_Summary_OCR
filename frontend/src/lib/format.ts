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
