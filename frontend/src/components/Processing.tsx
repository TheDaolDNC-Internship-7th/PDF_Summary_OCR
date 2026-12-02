// SCR-02 처리 중(로딩) / 오류: 단계 표시 · 경과 시간 · 오류 안내 · 다시 시도 (FR-09, FR-15)
import { useEffect, useState } from 'react'
import type { ApiError } from '../api/client'
import type { SummaryMode } from '../api/types'
import type { ExtractProgress } from '../lib/progress'

export type Stage = 'uploading' | 'extracting' | 'summarizing'

const STEPS: { key: Stage; done: string }[] = [
  { key: 'uploading', done: '업로드 완료' },
  { key: 'extracting', done: '텍스트 추출 완료' },
  { key: 'summarizing', done: '요약 완료' },
]

/** 추출 단계에서 하는 일: 텍스트 레이어 읽기 / OCR / 한글·Office 문서 변환 */
export type ExtractKind = 'text' | 'ocr' | 'hwp' | 'office'
const EXTRACT_LABEL: Record<ExtractKind, string> = {
  text: '텍스트 추출 중…', ocr: 'OCR 인식 중…', hwp: '한글(HWP) 문서 변환 중…', office: 'Office 문서 변환 중…',
}

/** 백엔드가 알려 주는 추출 진행 단계 (IF-01 ?stream=1) */
const STEP_LABEL: Record<string, string> = {
  text: '텍스트 읽는 중', ocr: '글자 인식(OCR) 중', figures: '그림·표 읽는 중',
}
const CONVERT_LABEL: Record<string, string> = {
  hwp: '한글(HWP) 문서 변환 중', office: 'Office 문서 변환 중',
}

/** 진행 문구와 막대 비율 — 그림 읽기는 쪽이 아니라 그림 개수 기준 (모든 쪽을 읽은 뒤 한꺼번에) */
export function progressView(p: ExtractProgress, kind: ExtractKind = 'hwp'): { text: string; pct: number | null } {
  const step = p.step === 'convert' ? (CONVERT_LABEL[kind] ?? '문서 변환 중') : (STEP_LABEL[p.step] ?? '처리 중')
  if (p.pages <= 0) return { text: `${step}…`, pct: null }
  const unit = p.step === 'figures' ? '그림' : '쪽'
  return { text: `${step}… ${unit} ${p.page}/${p.pages}`, pct: Math.min(100, Math.round(((p.page - 1) / p.pages) * 100)) }
}

/** 차례를 못 받은 요약 작업의 대기 문구. waitingNote 가 null 이 아니면 대기중 표시 */
export function summaryLabel(summaryMode: SummaryMode, jobNote: string, waitingNote: string | null): string {
  if (waitingNote != null) return `대기 중…${waitingNote}`
  return summaryMode === 'sections' ? `구간별로 요약 중…${jobNote}` : `요약 중…${jobNote}`
}

export function Processing({ stage, uploadPct, extractKind, startedAt, progress, summaryMode = 'default', jobNote = '', waitingNote }: {
  stage: Stage; uploadPct: number; extractKind: ExtractKind; startedAt: number; progress?: ExtractProgress
  summaryMode?: SummaryMode; jobNote?: string; waitingNote?: string
}) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)   // 1초마다 경과 시간 갱신
    return () => clearInterval(t)
  }, [])
  const live = progress && stage === 'extracting' ? progressView(progress, extractKind) : null
  const waiting = waitingNote != null && stage === 'summarizing'
  const label = stage === 'uploading' ? `업로드 중… ${uploadPct}%`
    : stage === 'extracting' ? (live?.text ?? EXTRACT_LABEL[extractKind])
    : summaryLabel(summaryMode, jobNote, waiting ? waitingNote ?? '' : null)
  const idx = STEPS.findIndex((s) => s.key === stage)
  const trail = waiting ? '앞 작업이 끝나는 대로 시작합니다'
    : STEPS.map((s, i) => (i < idx ? s.done : i === idx ? `${s.done.replace(' 완료', '')} 진행` : null))
      .filter(Boolean).join(' · ')
  const sec = Math.max(0, Math.floor((now - startedAt) / 1000))
  return (
    <div className="state-box" role="status" aria-live="polite">
      <div className="spinner" />
      <div className="state-title">{label}</div>
      {live?.pct != null && (
        <div className="progress-track" aria-hidden="true"><div className="progress-fill" style={{ width: `${live.pct}%` }} /></div>
      )}
      <div className="muted">{trail}</div>
      <div className="elapsed">경과 {sec >= 60 ? `${Math.floor(sec / 60)}분 ${sec % 60}초` : `${sec}초`}</div>
      {extractKind === 'ocr' && stage === 'extracting' && (
        <div className="muted small">스캔 문서는 글자 인식(OCR)에 페이지당 수십 초가 걸릴 수 있습니다.</div>
      )}
      {extractKind === 'hwp' && stage === 'extracting' && (
        <div className="muted small">한글 문서를 PDF 로 바꾼 뒤 글자를 읽습니다. 쪽수가 많으면 시간이 걸립니다.</div>
      )}
      {extractKind === 'office' && stage === 'extracting' && (
        <div className="muted small">Office 문서를 PDF 로 바꾼 뒤 글자를 읽습니다. 표·그림이 많으면 시간이 걸립니다.</div>
      )}
      {stage === 'extracting' && (
        <div className="muted small">그래프·표 그림 속 글자도 함께 읽습니다. 그림이 많은 문서는 몇 분 더 걸릴 수 있습니다.</div>
      )}
      {summaryMode === 'sections' && stage === 'summarizing' && !waiting && (
        <div className="muted small">내용 구간마다 요약한 뒤 전체 요약을 만듭니다. 기본 방식보다 시간이 더 걸립니다.</div>
      )}
      {waiting && (
        <div className="muted small">다른 파일 작업이 끝나면 자동으로 시작합니다. 잠시만 기다려 주세요.</div>
      )}
      <div className="muted small">처리 중에는 파일·요약 방식 선택과 시작하기를 쓸 수 없습니다.</div>
    </div>
  )
}

export function ErrorState({ error, onRetry }: { error: ApiError; onRetry: () => void }) {
  return (
    <div className="state-box error" role="alert">
      <div className="error-icon">!</div>
      <div className="state-title">{error.message}</div>
      {error.detail && <details className="muted small"><summary>자세히</summary>{error.detail}</details>}
      <button className="btn primary" onClick={onRetry}>다시 시도</button>
    </div>
  )
}
