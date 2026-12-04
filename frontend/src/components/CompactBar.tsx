// 시작 후 헤더 중앙에 붙는 알약 바: 파일명 | 요약 방식 | 시작하기
import { useRef, useState, type DragEvent } from 'react'
import type { SummaryMode } from '../api/types'
import { formatSize } from '../lib/files'
import { SUMMARY_MODE_OPTIONS } from '../lib/seg'
import { SegToggle } from './SegToggle'

interface Props {
  file: File | null
  /** 표시용 파일명 (원본 기준). file이 없을 때(서버 원본 미리보기 중)에도 칩을 보여준다 */
  fileName?: string | null
  accept: string
  busy: boolean
  canSubmit: boolean
  submitBlockedReason: string | null
  summaryMode: SummaryMode
  onSummaryMode: (m: SummaryMode) => void
  onSubmit: () => void
  onFile: (f: File) => void
  loading?: boolean
}

export function CompactBar(p: Props) {
  const input = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)
  const open = () => input.current?.click()
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDrag(false)
    const f = e.dataTransfer.files?.[0]
    if (f) p.onFile(f)
  }
  // 처리 중에도 다른 파일을 올릴 수 있다 — 진행 중인 작업은 서버 대기열에서 계속 (헤더 알약·완료 알림)
  const changeTitle = p.busy ? '다른 파일 올리기 (진행 중인 작업은 계속됩니다)' : '다른 파일로 바꾸기'
  return (
    <div className="compact-wrap">
      <div
        className={`compact-pill${drag ? ' drag' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
      >
        {(p.file || p.fileName) ? (
          <span className="compact-file" title={p.fileName ?? p.file?.name}>
            <span className="compact-name">{p.fileName ?? p.file?.name}</span>
            {p.file && <span className="muted small">{formatSize(p.file.size)}</span>}
          </span>
        ) : (
          <span className="compact-file muted small">{p.loading ? '문서 불러오는 중…' : '파일을 먼저 선택하세요'}</span>
        )}
        <SegToggle options={SUMMARY_MODE_OPTIONS} value={p.summaryMode} onChange={(v) => p.onSummaryMode(v as SummaryMode)} />
        <button
          type="button"
          className="btn primary compact-start"
          disabled={!p.canSubmit}
          title={p.submitBlockedReason ?? undefined}
          onClick={p.onSubmit}
        >
          시작하기
        </button>
      </div>
      <button
        type="button"
        className="compact-change"
        onClick={open}
        title={changeTitle}
        aria-label={changeTitle}
      >
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
          <path d="M4 7a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"
            fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
          <path d="M9 14.5h6M12.5 12l2.5 2.5-2.5 2.5"
            fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      <input
        ref={input}
        type="file"
        hidden
        accept={p.accept}
        onChange={(e) => { const f = e.target.files?.[0]; if (f) p.onFile(f); e.target.value = '' }}
      />
    </div>
  )
}
