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
  /** 표시용 파일명 (원본 기준). file이 없을 때(서버 원본 미리보기 중)에도 칩을 보여준다 */
  fileName?: string | null
  fileError: string | null
  accept: string[]
  maxMb: number
  busy: boolean                         // 처리 중에도 파일 고르기·추가 등록 가능 (서버 대기열). busy 는 안내 문구에만 쓴다
  canSubmit: boolean
  submitBlockedReason: string | null
  onFile: (f: File) => void
  onOpenSaved: (id: number, name: string) => void
  summaryMode: SummaryMode
  onSummaryMode: (m: SummaryMode) => void
  onSubmit: () => void
  compact?: boolean                       // 시작 후: 큰 화면을 접어 한 줄 바로
}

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
      // 행 = 문서×방식이라 같은 문서가 여러 번 올 수 있다 — 문서 ID로 중복 제거 후 5건
      const seen = new Set<number>()
      const recents: { id: number; name: string }[] = []
      for (const d of r.items) {
        if (seen.has(d.document_id)) continue
        seen.add(d.document_id)
        recents.push({ id: d.document_id, name: d.file_name })
        if (recents.length >= 5) break
      }
      if (alive) setRecent(recents)
    }).catch(() => undefined)
    return () => { alive = false }
  }, [])

  const open = () => input.current?.click()
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDrag(false)
    const f = e.dataTransfer.files?.[0]
    if (f) p.onFile(f)
  }
  return (
    <section
      className={`card upload-card${drag ? ' drag' : ''}${p.compact ? ' compact' : ''}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
      onDragLeave={() => setDrag(false)}
      onDrop={onDrop}
    >
      <div
        className="dropzone"
        onClick={p.file ? undefined : open}
        onKeyDown={p.file ? undefined : (e) => {
          if (e.target !== e.currentTarget) return
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() }
        }}
        role={p.file ? undefined : 'button' as const}
        tabIndex={p.file ? undefined : 0}
        aria-label={p.file ? undefined : '파일 선택: 클릭하거나 끌어다 놓으세요'}
      >
        <div className="dropzone-lead">
          <span className="dropzone-title">클릭 &amp; 드래그 드랍 하여 시작하기</span>
          <span className="dropzone-hint">{acceptHint(p.accept)} · 최대 {p.maxMb}MB</span>
          {p.fileError && <span className="dropzone-error" role="alert">{p.fileError}</span>}
          {(p.file || p.fileName) && (
            <div className="upload-ready" onClick={(e) => e.stopPropagation()}>
              <div className="file-info" title={p.fileName ?? p.file?.name}>
                <span className="file-name">{p.fileName ?? p.file?.name}</span>
                {p.file && <span className="muted small">{formatSize(p.file.size)}</span>}
                <button type="button" className="btn sm" onClick={() => open()}
                  title={p.busy ? '다른 파일 올리기 (진행 중인 작업은 계속됩니다)' : '다른 파일로 바꾸기'}>변경하기</button>
              </div>
              <div className="go-row">
                <SegToggle options={SUMMARY_MODE_OPTIONS} value={p.summaryMode} onChange={(v) => p.onSummaryMode(v as SummaryMode)} />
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
