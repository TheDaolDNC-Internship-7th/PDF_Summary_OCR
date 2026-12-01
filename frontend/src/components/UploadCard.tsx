// SCR-01 업로드 카드: 파일 선택(버튼 + 드래그 앤 드롭) · 선택 파일 · 요약 방식 · 요약하기
// v0.16: 요약 모델은 로컬 모델만 (ChatGPT 선택 제거), 그림 속 글자 읽기는 항상 켬 (선택 제거)
import { useRef, useState, type DragEvent } from 'react'
import type { SummaryMode } from '../api/types'
import { formatSize } from '../lib/files'

interface Props {
  file: File | null
  fileError: string | null
  accept: string[]
  busy: boolean                         // 처리 중이면 파일·요약 방식·요약하기 잠금 (SCR-02 기능 3)
  canSubmit: boolean
  submitBlockedReason: string | null
  onFile: (f: File) => void
  summaryMode: SummaryMode
  onSummaryMode: (m: SummaryMode) => void
  onSubmit: () => void
}

const BUSY = '처리 중에는 바꿀 수 없습니다'

export function UploadCard(p: Props) {
  const input = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDrag(false)
    if (p.busy) return
    const f = e.dataTransfer.files?.[0]
    if (f) p.onFile(f)
  }

  return (
    <section
      className={`card upload-card${drag ? ' drag' : ''}`}
      onDragOver={(e) => { e.preventDefault(); if (!p.busy) setDrag(true) }}
      onDragLeave={() => setDrag(false)}
      onDrop={onDrop}
    >
      <div className="upload-row">
        <div className={`file-box${p.busy ? ' disabled' : ''}`} title={p.busy ? BUSY : '클릭하거나 파일을 끌어다 놓으세요'}>
          <button type="button" className="btn" disabled={p.busy} onClick={() => input.current?.click()}>파일 선택</button>
          <span className="file-name">{p.file ? p.file.name : '선택된 파일 없음'}</span>
          <span className="drop-hint">또는 여기로 끌어다 놓기</span>
          <input
            ref={input}
            type="file"
            hidden
            accept={p.accept.join(',')}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) p.onFile(f); e.target.value = '' }}
          />
        </div>

        <fieldset className="summary-mode" disabled={p.busy} title={p.busy ? BUSY : undefined} aria-label="요약 방식">
          <span className="muted">요약 방식</span>
          <label title="문서 전체를 하나의 요약으로 만듭니다.">
            <input type="radio" name="summary-mode" checked={p.summaryMode === 'default'} onChange={() => p.onSummaryMode('default')} />
            기본
          </label>
          <label title={'원문의 제목 구조로 내용 구간을 나눠 구간마다 요약하고, 전체 요약도 함께 만듭니다.\n'
            + '짧거나 구조가 없는 문서는 전체 요약만 나옵니다. 기본보다 시간이 더 걸립니다.'}>
            <input type="radio" name="summary-mode" checked={p.summaryMode === 'sections'} onChange={() => p.onSummaryMode('sections')} />
            구간별
          </label>
        </fieldset>

        <button
          type="button"
          className="btn primary"
          disabled={!p.canSubmit}
          title={p.submitBlockedReason ?? undefined}
          onClick={p.onSubmit}
        >
          요약하기
        </button>
      </div>

      <div className="upload-meta">
        {p.file && !p.fileError && <span>선택: {p.file.name} ({formatSize(p.file.size)})</span>}
        {p.fileError && <span className="err">{p.fileError}</span>}
        {!p.file && !p.fileError && <span className="muted">PDF · 이미지(PNG, JPG, TIFF) · 한글(HWP, HWPX) · Office · 최대 20MB</span>}
      </div>
    </section>
  )
}
