// SCR-01 진입점: 큰 타이틀·종류별 카드·최근 파일. 파일이 붙으면 아래에 이어붙인다
// v0.16: 요약 모델은 로컬 모델만 (ChatGPT 선택 제거), 그림 속 글자 읽기는 항상 켬 (선택 제거)
import { useEffect, useRef, useState, type DragEvent } from 'react'
import { api } from '../api/client'
import type { SummaryMode } from '../api/types'
import { formatSize } from '../lib/files'
import { SUMMARY_MODE_OPTIONS } from '../lib/seg'
import { SegToggle } from './SegToggle'

interface Props {
  file: File | null
  fileError: string | null
  accept: string[]
  maxMb: number
  busy: boolean                         // 처리 중이면 파일·요약 방식·시작하기 잠금 (SCR-02 기능 3)
  canSubmit: boolean
  submitBlockedReason: string | null
  onFile: (f: File) => void
  onOpenSaved: (id: number, name: string) => void
  summaryMode: SummaryMode
  onSummaryMode: (m: SummaryMode) => void
  onSubmit: () => void
  compact?: boolean                       // 시작 후: 큰 화면을 접어 한 줄 바로
}

const BUSY = '처리 중에는 바꿀 수 없습니다'
const IMG = ['.png', '.jpg', '.jpeg', '.tif', '.tiff']
const HWP = ['.hwp', '.hwpx']
const OFFICE = ['.docx', '.xlsx', '.pptx', '.doc', '.xls', '.ppt']

/** 허용 확장자를 'PDF · 이미지(PNG, JPG…) · 한글(HWP, HWPX) · Office' 형태로 묶어 보여준다 */
function acceptHint(accept: string[]): string {
  const set = new Set(accept.map((e) => e.toLowerCase()))
  const upper = (es: string[]) => es.filter((e) => set.has(e)).map((e) => e.slice(1).toUpperCase())
  const parts: string[] = []
  if (set.has('.pdf')) parts.push('PDF')
  const imgs = upper(IMG)
  if (imgs.length) parts.push(`이미지(${imgs.join(', ')})`)
  const hwps = upper(HWP)
  if (hwps.length) parts.push(`한글(${hwps.join(', ')})`)
  if (OFFICE.some((e) => set.has(e))) parts.push('Office')
  const known = new Set(['.pdf', ...IMG, ...HWP, ...OFFICE])
  const rest = [...set].filter((e) => !known.has(e)).map((e) => e.replace(/^\./, '').toUpperCase())
  if (rest.length) parts.push(rest.join(', '))
  return parts.join(' · ')
}

function DocIcon() {
  return (
    <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true">
      <path d="M6 3h8l4 4v14H6z" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
      <path d="M14 3v4h4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
    </svg>
  )
}

export function UploadCard(p: Props) {
  const input = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)
  const [recent, setRecent] = useState<{ id: number; name: string }[] | null>(null)
  useEffect(() => {                                  // 최근 파일: 있으면 진입 화면에, 없거나 실패하면 숨김
    let alive = true
    api.list('', 1).then((r) => {
      if (alive) setRecent(r.items.slice(0, 5).map((d) => ({ id: d.document_id, name: d.file_name })))
    }).catch(() => undefined)
    return () => { alive = false }
  }, [])

  const open = () => input.current?.click()
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDrag(false)
    if (p.busy) return
    const f = e.dataTransfer.files?.[0]
    if (f) p.onFile(f)
  }
  return (
    <section
      className={`card upload-card${drag ? ' drag' : ''}${p.compact ? ' compact' : ''}`}
      onDragOver={(e) => { e.preventDefault(); if (!p.busy) setDrag(true) }}
      onDragLeave={() => setDrag(false)}
      onDrop={onDrop}
    >
      <div
        className="dropzone"
        onClick={p.file || p.busy ? undefined : open}
        onKeyDown={p.file ? undefined : (e) => {
          if (p.busy || e.target !== e.currentTarget) return
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() }
        }}
        role={p.file ? undefined : 'button' as const}
        tabIndex={p.file || p.busy ? undefined : 0}
        aria-label={p.file ? undefined : '파일 선택: 클릭하거나 끌어다 놓으세요'}
      >
        <div className="dropzone-lead">
          <span className="dropzone-title">클릭 &amp; 드래그 드랍 하여 시작하기</span>
          <span className="dropzone-hint">{acceptHint(p.accept)} · 최대 {p.maxMb}MB</span>
          {p.fileError && <span className="dropzone-error" role="alert">{p.fileError}</span>}
          {p.file && (
            <div className="upload-ready" onClick={(e) => e.stopPropagation()}>
              <div className="file-info" title={p.file.name}>
                <span className="file-name">{p.file.name}</span>
                <span className="muted small">{formatSize(p.file.size)}</span>
                <button type="button" className="btn sm" disabled={p.busy} onClick={() => open()}
                  title={p.busy ? BUSY : '다른 파일로 바꾸기'}>변경하기</button>
              </div>
              <div className="go-row">
                <SegToggle options={SUMMARY_MODE_OPTIONS} value={p.summaryMode} disabled={p.busy} onChange={(v) => p.onSummaryMode(v as SummaryMode)} />
                <button
                  type="button"
                  className="btn primary start"
                  disabled={!p.canSubmit}
                  title={p.submitBlockedReason ?? undefined}
                  onClick={p.onSubmit}
                >
                  시작하기
                </button>
              </div>
            </div>
          )}
        </div>
        {recent && recent.length > 0 && (
          <div className="recent" onClick={(e) => e.stopPropagation()}>
            <div className="recent-title">최근 파일 열기</div>
            <ul>
              {recent.map((r) => (
                <li key={r.id}>
                  <button type="button" onClick={() => p.onOpenSaved(r.id, r.name)} title={r.name}>
                    <DocIcon />
                    <span>{r.name}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <input
        ref={input}
        type="file"
        hidden
        accept={p.accept.join(',')}
        onChange={(e) => { const f = e.target.files?.[0]; if (f) p.onFile(f); e.target.value = '' }}
      />
    </section>
  )
}
