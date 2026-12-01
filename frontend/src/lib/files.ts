// 파일 선택 즉시 검사 (SCR-01 화면 기능 1). 최종 검사(파일 서명)는 백엔드가 한 번 더 한다.
import { MSG, sizeLimitMessage } from '../messages'

export const DEFAULT_EXTS = ['.pdf', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.hwp', '.hwpx',
  '.docx', '.xlsx', '.pptx', '.doc', '.xls', '.ppt']

export function extOf(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i).toLowerCase() : ''
}

/** 통과하면 null, 아니면 화면에 보여줄 메시지 */
export function checkFile(file: File, allowed: string[], maxMb: number): string | null {
  if (!allowed.includes(extOf(file.name))) return MSG['MSG-01']
  if (file.size > maxMb * 1024 * 1024) return sizeLimitMessage(maxMb)
  if (file.size === 0) return MSG['MSG-01']
  return null
}

export function isPdf(file: File): boolean {
  return extOf(file.name) === '.pdf'
}

/** 한글 문서(.hwp/.hwpx) — 브라우저가 직접 못 그려, 업로드 후 백엔드가 변환한 PDF 로 미리보기 */
export function isHwp(file: File | { name: string }): boolean {
  return ['.hwp', '.hwpx'].includes(extOf(file.name))
}

/** Office 문서(docx/xlsx/pptx/doc/xls/ppt) — HWP 와 마찬가지로 변환 후 미리보기 */
export function isOffice(file: File | { name: string }): boolean {
  return ['.docx', '.xlsx', '.pptx', '.doc', '.xls', '.ppt'].includes(extOf(file.name))
}

/** '보고서.hwp' → '보고서.pdf' (변환 미리보기 파일 이름) */
export function pdfName(name: string): string {
  return name.replace(/\.[^.]+$/, '') + '.pdf'
}

/** 브라우저(Chrome)가 직접 보여줄 수 있는 이미지인지 — TIFF 는 미리보기 불가 */
export function isPreviewableImage(file: File): boolean {
  return ['.png', '.jpg', '.jpeg'].includes(extOf(file.name))
}

export function formatSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)}MB` : `${Math.max(1, Math.round(bytes / 1024))}KB`
}
