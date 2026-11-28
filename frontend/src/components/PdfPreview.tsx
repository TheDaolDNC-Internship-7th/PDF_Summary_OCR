// SCR-01 구성 요소 7: PDF 미리보기 (썸네일 목록 + 큰 화면, 썸네일 클릭 시 해당 페이지) — FR-02
import { useEffect, useState } from 'react'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import { isPdf, isPreviewableImage } from '../lib/files'
import { loadPdf, renderPage } from '../lib/pdf'

const THUMB_W = 72
const MAX_THUMBS = 30

export function PdfPreview({ file, onInfo }: { file: File | null; onInfo?: (i: { pages: number; needsOcr: boolean }) => void }) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null)
  const [thumbs, setThumbs] = useState<string[]>([])
  const [current, setCurrent] = useState(1)
  const [big, setBig] = useState<string | null>(null)
  const [imgUrl, setImgUrl] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  // 파일을 읽는다 (파일이 바뀌면 부모가 key 를 바꿔 이 컴포넌트를 새로 만든다)
  useEffect(() => {
    let alive = true
    if (!file) return
    if (!isPdf(file)) {
      onInfo?.({ pages: 1, needsOcr: true })            // 이미지는 항상 OCR
      if (isPreviewableImage(file)) {
        const url = URL.createObjectURL(file)
        setImgUrl(url)
        return () => { alive = false; URL.revokeObjectURL(url) }
      }
      return
    }
    loadPdf(file).then(async (l) => {
      if (!alive) return
      setDoc(l.doc)
      onInfo?.({ pages: l.pageCount, needsOcr: l.needsOcr })
      const n = Math.min(l.pageCount, MAX_THUMBS)
      for (let i = 1; i <= n && alive; i++) {
        const t = await renderPage(l.doc, i, THUMB_W * 2)
        if (alive) setThumbs((prev) => [...prev, t])
      }
    }).catch(() => alive && setError('미리보기를 만들 수 없는 PDF 입니다.'))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file])

  // 큰 화면 페이지
  useEffect(() => {
    let alive = true
    if (doc) renderPage(doc, current, 900).then((u) => alive && setBig(u)).catch(() => undefined)
    return () => { alive = false }
  }, [doc, current])

  if (!file) return <div className="preview empty">PDF 미리보기</div>
  if (error) return <div className="preview empty">{error}</div>
  if (!isPdf(file)) {
    return (
      <div className="preview">
        {imgUrl ? <img className="preview-big" src={imgUrl} alt={file.name} />
          : <div className="preview empty">이 형식(TIFF)은 브라우저 미리보기를 지원하지 않습니다.</div>}
      </div>
    )
  }
  return (
    <div className="preview">
      <div className="thumbs">
        {thumbs.map((t, i) => (
          <button key={i} className={`thumb${current === i + 1 ? ' active' : ''}`} onClick={() => setCurrent(i + 1)} title={`${i + 1}쪽`}>
            <img src={t} alt={`${i + 1}쪽`} />
            <span>{i + 1}</span>
          </button>
        ))}
      </div>
      <div className="preview-main">
        {big ? <img className="preview-big" src={big} alt={`${current}쪽`} /> : <div className="preview empty">불러오는 중…</div>}
        {doc && (
          <div className="pager">
            <button className="btn sm" disabled={current <= 1} onClick={() => setCurrent((c) => c - 1)}>‹</button>
            <span>{current} / {doc.numPages}</span>
            <button className="btn sm" disabled={current >= doc.numPages} onClick={() => setCurrent((c) => c + 1)}>›</button>
          </div>
        )}
      </div>
    </div>
  )
}
