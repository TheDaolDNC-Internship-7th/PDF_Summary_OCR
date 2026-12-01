// SCR-01 업로드 카드: 파일 선택(버튼 + 드래그 앤 드롭) · 선택 파일 · LLM 선택 · 요약하기
import { useRef, useState, type DragEvent } from 'react'
import type { LlmChoice, ModelState, SummaryMode } from '../api/types'
import { formatSize } from '../lib/files'
import { MSG } from '../messages'

interface Props {
  file: File | null
  fileError: string | null
  accept: string[]
  llm: LlmChoice
  llmStates: Record<string, ModelState> | null
  busy: boolean                         // 처리 중이면 파일·모델·요약하기 잠금 (SCR-02 기능 3)
  canSubmit: boolean
  submitBlockedReason: string | null
  onFile: (f: File) => void
  onLlm: (l: LlmChoice) => void
  imageOcr: boolean
  onImageOcr: (v: boolean) => void
  summaryMode: SummaryMode
  onSummaryMode: (m: SummaryMode) => void
  onSubmit: () => void
}

const BUSY = '처리 중에는 바꿀 수 없습니다'

export function UploadCard(p: Props) {
  const input = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)
  const openai = p.llmStates?.openai
  const local = p.llmStates?.local
  const openaiOff = !openai?.available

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

        <fieldset className="llm" disabled={p.busy} title={p.busy ? BUSY : undefined}>
          <label title={local && !local.available ? `준비 안 됨: ${local.reason}` : local?.name}>
            <input type="radio" name="llm" checked={p.llm === 'local'} onChange={() => p.onLlm('local')} />
            로컬 모델<span className="muted">(기본)</span>
          </label>
          <label className={openaiOff ? 'off' : ''} title={openaiOff ? `사용 불가: ${openai?.reason ?? '설정 없음'}` : openai?.name}>
            <input type="radio" name="llm" disabled={openaiOff} checked={p.llm === 'openai'} onChange={() => p.onLlm('openai')} />
            ChatGPT
          </label>
        </fieldset>

        <fieldset className="llm summary-mode" disabled={p.busy} title={p.busy ? BUSY : undefined} aria-label="요약 방식">
          <span className="muted">요약 방식</span>
          <label title="문서 전체를 하나의 요약으로 만듭니다 (기존 방식).">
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
        <label className={`image-ocr${p.busy ? ' off' : ''}`}
          title={'PDF·한글 문서에서 본문 글자가 있는 쪽의 그래프·캡처 이미지 속 글자도 OCR 로 읽습니다.\n'
            + '그래프가 많은 문서는 몇 분 더 걸릴 수 있습니다. (스캔 쪽·이미지 파일은 이 설정과 관계없이 항상 OCR)'}>
          <input type="checkbox" checked={p.imageOcr} disabled={p.busy} onChange={(e) => p.onImageOcr(e.target.checked)} />
          그림 속 글자도 읽기 <span className="muted">(느림)</span>
        </label>
        {p.file && !p.fileError && <span>선택: {p.file.name} ({formatSize(p.file.size)})</span>}
        {p.fileError && <span className="err">{p.fileError}</span>}
        {!p.file && !p.fileError && <span className="muted">PDF · 이미지(PNG, JPG, TIFF) · 한글(HWP, HWPX) · 최대 20MB</span>}
      </div>
      {p.llm === 'openai' && <div className="notice">{MSG['MSG-07']}</div>}
    </section>
  )
}
