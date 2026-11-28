// pdf.js: PDF 미리보기(FR-02) + 스캔 페이지 판별(처리 단계 문구 'OCR 인식 중' 용)
import { GlobalWorkerOptions, getDocument, type PDFDocumentProxy } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

GlobalWorkerOptions.workerSrc = workerUrl

export interface LoadedPdf {
  doc: PDFDocumentProxy
  pageCount: number
  /** 텍스트 레이어가 거의 없는(=OCR 이 필요한) 페이지가 하나라도 있는지 */
  needsOcr: boolean
}

const MIN_TEXT_CHARS = 20   // backend config extract.min_text_chars 와 같은 기준

export async function loadPdf(file: File, checkPages = 5): Promise<LoadedPdf> {
  const doc = await getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise
  let needsOcr = false
  for (let i = 1; i <= Math.min(doc.numPages, checkPages); i++) {
    const content = await (await doc.getPage(i)).getTextContent()
    const chars = content.items.map((it) => ('str' in it ? it.str : '')).join('').replace(/\s/g, '').length
    if (chars < MIN_TEXT_CHARS) {
      needsOcr = true
      break
    }
  }
  return { doc, pageCount: doc.numPages, needsOcr }
}

/** 페이지를 이미지(data URL)로 렌더 — width 픽셀 폭에 맞춤 */
export async function renderPage(doc: PDFDocumentProxy, pageNo: number, width: number): Promise<string> {
  const page = await doc.getPage(pageNo)
  const base = page.getViewport({ scale: 1 })
  const viewport = page.getViewport({ scale: width / base.width })
  const canvas = document.createElement('canvas')
  canvas.width = Math.floor(viewport.width)
  canvas.height = Math.floor(viewport.height)
  await page.render({ canvas, viewport }).promise
  return canvas.toDataURL('image/png')
}
