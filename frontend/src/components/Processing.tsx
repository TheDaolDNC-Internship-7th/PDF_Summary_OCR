// SCR-02 처리 중(로딩) / 오류: 단계 표시 · 경과 시간 · 오류 안내 · 다시 시도 (FR-09, FR-15)
import { useEffect, useState } from 'react'
import type { ApiError } from '../api/client'

export type Stage = 'uploading' | 'extracting' | 'summarizing'

const STEPS: { key: Stage; done: string }[] = [
  { key: 'uploading', done: '업로드 완료' },
  { key: 'extracting', done: '텍스트 추출 완료' },
  { key: 'summarizing', done: '요약 완료' },
]

export function Processing({ stage, uploadPct, needsOcr, startedAt }: {
  stage: Stage; uploadPct: number; needsOcr: boolean; startedAt: number
}) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)   // 1초마다 경과 시간 갱신
    return () => clearInterval(t)
  }, [])
  const label = stage === 'uploading' ? `업로드 중… ${uploadPct}%`
    : stage === 'extracting' ? (needsOcr ? 'OCR 인식 중…' : '텍스트 추출 중…')
    : '요약 중…'
  const idx = STEPS.findIndex((s) => s.key === stage)
  const trail = STEPS.map((s, i) => (i < idx ? s.done : i === idx ? `${s.done.replace(' 완료', '')} 진행` : null))
    .filter(Boolean).join(' · ')
  const sec = Math.max(0, Math.floor((now - startedAt) / 1000))
  return (
    <div className="state-box" role="status" aria-live="polite">
      <div className="spinner" />
      <div className="state-title">{label}</div>
      <div className="muted">{trail}</div>
      <div className="elapsed">경과 {sec >= 60 ? `${Math.floor(sec / 60)}분 ${sec % 60}초` : `${sec}초`}</div>
      {needsOcr && stage === 'extracting' && (
        <div className="muted small">스캔 문서는 글자 인식(OCR)에 페이지당 수십 초가 걸릴 수 있습니다.</div>
      )}
      <div className="muted small">처리 중에는 파일·모델 선택과 요약하기를 쓸 수 없습니다.</div>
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
