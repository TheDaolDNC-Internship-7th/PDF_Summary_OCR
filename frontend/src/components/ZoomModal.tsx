// 미리보기 확대 팝업: 현재 페이지를 크게, 확대/축소 · 페이지 이동 · Esc/바깥 클릭으로 닫기
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import { renderPage } from '../lib/pdf'

interface Props {
  title: string
  doc: PDFDocumentProxy | null      // PDF 면 페이지를 고해상도로 다시 렌더
  imageUrl: string | null           // 이미지 파일이면 그대로
  page: number
  onPage: (p: number) => void
  onClose: () => void
}

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3]
const RENDER_W = 2000              // 확대해도 글자가 깨지지 않을 해상도

export function ZoomModal({ title, doc, imageUrl, page, onPage, onClose }: Props) {
  // 렌더 결과를 쪽 번호와 함께 보관 — 페이지를 넘긴 직후 이전 쪽 그림이 새 쪽 번호로 보이지 않게
  const [rendered, setRendered] = useState<{ page: number; url: string } | null>(null)
  const src = imageUrl ?? (rendered?.page === page ? rendered.url : null)
  const [zi, setZi] = useState(2)  // ZOOMS[2] = 100% (= 창 폭에 맞춤)
  const closeBtn = useRef<HTMLButtonElement>(null)
  const pages = doc?.numPages ?? 1

  useEffect(() => {
    let alive = true
    if (doc) renderPage(doc, page, RENDER_W).then((url) => alive && setRendered({ page, url })).catch(() => undefined)
    return () => { alive = false }
  }, [doc, page])

  // Esc 닫기, ←/→ 페이지, +/- 확대. 열려 있는 동안 뒤 화면 스크롤 막기
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      else if (e.key === 'ArrowRight' && page < pages) onPage(page + 1)
      else if (e.key === 'ArrowLeft' && page > 1) onPage(page - 1)
      else if (e.key === '+' || e.key === '=') setZi((z) => Math.min(ZOOMS.length - 1, z + 1))
      else if (e.key === '-') setZi((z) => Math.max(0, z - 1))
    }
    window.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    closeBtn.current?.focus()
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prev }
  }, [page, pages, onPage, onClose])

  // body 에 바로 그린다: 미리보기 칸(position: sticky)의 쌓임 맥락 안에 있으면 z-index 와 상관없이
  // 오른쪽 결과 영역(원문·요약문)이 팝업 위로 겹쳐 보인다
  return createPortal(
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={`${title} 확대 보기`} onClick={(e) => e.stopPropagation()}>
        <div className="modal-bar">
          <span className="modal-title" title={title}>{title}</span>
          <div className="modal-tools">
            {doc && (
              <>
                <button className="btn sm" disabled={page <= 1} onClick={() => onPage(page - 1)} title="이전 페이지 (←)">‹</button>
                <span className="muted">{page} / {pages}</span>
                <button className="btn sm" disabled={page >= pages} onClick={() => onPage(page + 1)} title="다음 페이지 (→)">›</button>
                <span className="sep" />
              </>
            )}
            <button className="btn sm" disabled={zi === 0} onClick={() => setZi(zi - 1)} title="축소 (-)">−</button>
            <button className="btn sm zoom-level" onClick={() => setZi(2)} title="창 폭에 맞춤">{Math.round(ZOOMS[zi] * 100)}%</button>
            <button className="btn sm" disabled={zi === ZOOMS.length - 1} onClick={() => setZi(zi + 1)} title="확대 (+)">+</button>
            <span className="sep" />
            <button ref={closeBtn} className="btn sm" onClick={onClose} title="닫기 (Esc)" aria-label="닫기">✕</button>
          </div>
        </div>
        <div className="modal-body">
          {src ? <img src={src} alt={`${title} ${page}쪽`} style={{ width: `${ZOOMS[zi] * 100}%` }} />
            : <div className="muted center">불러오는 중…</div>}
        </div>
      </div>
    </div>,
    document.body,
  )
}
