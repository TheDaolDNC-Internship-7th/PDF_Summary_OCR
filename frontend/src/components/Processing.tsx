// SCR-02 처리 중(로딩) / 오류: 단계 표시 · 경과 시간 · 오류 안내 · 다시 시도 (FR-09, FR-15)
import { useEffect, useState } from 'react'
import type { ApiError } from '../api/client'
import type { SummaryMode } from '../api/types'
import { MODE_LABEL } from '../messages'
import { partialSummary } from '../lib/draft'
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
  note: '긴 문서를 나눠 메모하는 중', section: '구간별로 요약 중', final: '최종 요약 작성 중',   // IF-02 ?stream=1
}
const STEP_UNIT: Record<string, string> = { figures: '그림', note: '조각', section: '구간' }
const CONVERT_LABEL: Record<string, string> = {
  hwp: '한글(HWP) 문서 변환 중', office: 'Office 문서 변환 중',
}

/** 진행 문구와 막대 비율 — 그림 읽기는 쪽이 아니라 그림 개수 기준 (모든 쪽을 읽은 뒤 한꺼번에) */
export function progressView(p: ExtractProgress, kind: ExtractKind = 'hwp'): { text: string; pct: number | null } {
  const step = p.step === 'convert' ? (CONVERT_LABEL[kind] ?? '문서 변환 중') : (STEP_LABEL[p.step] ?? '처리 중')
  if (p.pages <= 0) return { text: `${step}…`, pct: null }
  const unit = STEP_UNIT[p.step] ?? '쪽'
  return { text: `${step}… ${unit} ${p.page}/${p.pages}`, pct: Math.min(100, Math.round(((p.page - 1) / p.pages) * 100)) }
}

/** 차례를 못 받은 요약 작업의 대기 문구. waitingNote 가 null 이 아니면 대기중 표시 */
export function summaryLabel(summaryMode: SummaryMode, jobNote: string, waitingNote: string | null): string {
  if (waitingNote != null) return `대기 중…${waitingNote}`
  return summaryMode === 'sections' ? `구간별로 요약 중…${jobNote}` : `요약 중…${jobNote}`
}

/** progress: 추출·요약 단계 (IF-01/02 ?stream=1 또는 작업 큐 WS), draft: 생성 중인 최종 요약 JSON,
 *  jobNote: 단계 문구 뒤에 붙일 말 (구간 제목 등), waitingNote: 차례를 기다리는 요약 작업이면 대기 문구,
 *  fileName: 작업중 파일 표시 (화면을 이동해도 어떤 파일인지 잊지 않게) */
export function Processing({ stage, uploadPct, extractKind, startedAt, progress, draft, summaryMode = 'default', jobNote = '', waitingNote, fileName }: {
  stage: Stage; uploadPct: number; extractKind: ExtractKind; startedAt: number; progress?: ExtractProgress
  draft?: string; summaryMode?: SummaryMode; jobNote?: string; waitingNote?: string; fileName?: string
}) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)   // 1초마다 경과 시간 갱신
    return () => clearInterval(t)
  }, [])
  const waiting = waitingNote != null && (stage === 'summarizing' || stage === 'extracting')
  const live = progress && stage !== 'uploading' && !waiting ? progressView(progress, extractKind) : null
  const label = stage === 'uploading' ? `업로드 중… ${uploadPct}%`
    : waiting ? summaryLabel(summaryMode, jobNote, waitingNote ?? '')
    : live ? `${live.text}${stage === 'summarizing' ? jobNote : ''}`
    : stage === 'extracting' ? EXTRACT_LABEL[extractKind]
    : summaryLabel(summaryMode, jobNote, null)
  const idx = STEPS.findIndex((s) => s.key === stage)
  const trail = waiting ? '앞 작업이 끝나는 대로 시작합니다'
    : STEPS.map((s, i) => (i < idx ? s.done : i === idx ? `${s.done.replace(' 완료', '')} 진행` : null))
      .filter(Boolean).join(' · ')
  const sec = Math.max(0, Math.floor((now - startedAt) / 1000))
  return (
    <div className="state-box" role="status" aria-live="polite">
      <div className="spinner" />
      <div className="muted small">[{MODE_LABEL[summaryMode]}]</div>
      {fileName && <div className="muted small" title={fileName}>{fileName}</div>}
      <div className="state-title">{label}</div>
      {live?.pct != null && (
        <div className="progress-track" aria-hidden="true"><div className="progress-fill" style={{ width: `${live.pct}%` }} /></div>
      )}
      <div className="muted">{trail}</div>
      {stage === 'summarizing' && draft && <DraftView raw={draft} />}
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
      <div className="muted small">다른 파일을 올리거나 목록을 봐도 이 작업은 계속됩니다. 끝나면 알려 드립니다 (위쪽 작업 알약).</div>
    </div>
  )
}

/** 생성 중인 최종 요약 미리보기 — 완료되면 결과 화면(정리된 요약)으로 바뀐다 */
function DraftView({ raw }: { raw: string }) {
  const d = partialSummary(raw)
  if (!d.overview && !d.points.length) return null
  return (
    <div className="draft-summary" aria-live="off">
      {d.overview && <p>{d.overview}</p>}
      {d.points.length > 0 && (
        <ul>{d.points.map((p, i) => <li key={i}><b>{p.title}</b>{p.description && ` — ${p.description}`}</li>)}</ul>
      )}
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
