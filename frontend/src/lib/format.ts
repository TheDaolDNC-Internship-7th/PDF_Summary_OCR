import type { DocumentDetail } from '../api/types'

/** SCR-03 문서 정보 한 줄: 파일명 · 페이지 수 · OCR 사용 여부 · 사용 모델 */
export function docInfoLine(d: DocumentDetail): string {
  const llm = d.llm === 'openai' ? 'ChatGPT' : '로컬 모델'
  return [d.file_name, `${d.page_count}쪽`, d.ocr_used ? 'OCR 사용' : '텍스트 추출',
    d.llm_model ? `${llm}(${d.llm_model})` : null].filter(Boolean).join(' · ')
}
