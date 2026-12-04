// 작업 큐 순수 헬퍼 (테스트 가능 부분). 렌더는 JobPill 이, 구독은 useJobs 가 담당.
import type { JobInfo } from '../api/types'

/** 알약에 띄우는 상태: 업로드·추출·대기·요약 실행중 (서버 확정분만) */
export const isPillJob = (j: JobInfo) =>
  j.status === 'uploading' || j.status === 'extracting' || j.status === 'waiting'
  || j.status === 'queued' || j.status === 'running'

/** 대기열 순서 키: 요약(queued)은 큐 진입 시각, 추출 대기(waiting)는 업로드 도착 시각.
 *  백엔드 FIFO(_order_key)와 같은 기준 — created_at 으로만 따지면 뒤늦게 등록한 요약이 맨 앞으로 뛴다 */
export function waitKey(j: JobInfo): number {
  return j.status === 'queued' ? (j.queued_at ?? j.created_at) : j.created_at
}

/** 대기열(요약 대기 + 추출 대기, FIFO순). 알약·목록의 `대기 N번째` 표시용 */
export function waitList(jobs: JobInfo[]): JobInfo[] {
  return jobs
    .filter((j) => j.status === 'queued' || j.status === 'waiting')
    .sort((a, b) => waitKey(a) - waitKey(b))
}

/** 대기열에서의 순서 (0부터). 대기열 밖이면 -1 */
export function waitIndex(jobs: JobInfo[], job: JobInfo): number {
  return waitList(jobs).findIndex((j) => j.job_id === job.job_id)
}

/** 이어보기 대상 (요약 대기·실행중 + 문서 연결됨) */
export const isFollowableJob = (j: JobInfo): j is JobInfo & { document_id: number } =>
  (j.status === 'queued' || j.status === 'running') && j.document_id != null

/** 알약 항목의 부모 키: 연결된 문서가 부모다. 미연결 업로드는 아직 부모가 없어서
 *  각자 따로 보인다 (같은 바이트라도 업로드마다 별개 작업 — 묶어버리면 구분이 안 됨). */
export function jobParentKey(j: JobInfo): string {
  if (j.document_id != null) return `doc:${j.document_id}`
  return `job:${j.job_id}`
}

/** 부모 식별 토큰: 같은 바이트(내용 해시)면 같은 값이라 부모가 같다고 판단할 수 있다.
 *  해시가 없으면 작업 ID로 (고유값 — 같은 부모 아님을 뜻함). */
export function parentMark(j: JobInfo): string {
  return (j.content_hash ?? j.job_id).slice(0, 6)
}

export interface JobFamily { key: string; jobs: JobInfo[] }

/** 알약 목록을 부모별로 묶는다 (첫 등장 순서 유지). 1건짜리 가족도 그대로 둔다. */
export function groupJobsByParent(jobs: JobInfo[]): JobFamily[] {
  const map = new Map<string, JobInfo[]>()
  for (const j of jobs) {
    const k = jobParentKey(j)
    const arr = map.get(k)
    if (arr) arr.push(j)
    else map.set(k, [j])
  }
  return [...map.entries()].map(([key, fjobs]) => ({ key, jobs: fjobs }))
}

/** 알약 헤더에 띄울 작업: 화면이 따라가는 작업 우선, 없으면 실행중, 없으면 첫 항목.
 *  대기열을 보고 있는데 실행중이 대신 뜨지 않게 한다. 따라가던 작업이 목록에
 *  없으면(완료·소멸) 기존대로 실행중·첫 항목으로. */
export function pillPrimaryJob(jobs: JobInfo[], focusJobId?: string | null): JobInfo {
  if (focusJobId) {
    const focused = jobs.find((j) => j.job_id === focusJobId)
    if (focused) return focused
  }
  return jobs.find((j) => j.status === 'running') ?? jobs[0]
}

/** 토글 진입 문서 결정: 대상 슬롯이 진행중·로딩·오류면 그 화면을 유지하고,
 *  그 외에는 토글 전 보고 있던 슬롯의 부모를 우선한다 (같은 부모의 다른 방식).
 *  알약으로 들어와 토글해도 남의 문서가 뜨지 않게. */
export function toggleDocId(opts: {
  srcDocId?: number | null
  dstBusy: boolean
  dstDocId?: number | null
  dstTrackedDocId?: number | null
  dstResultDocId?: number | null
}): number | undefined {
  if (!opts.dstBusy && opts.srcDocId != null) return opts.srcDocId
  return opts.dstDocId ?? opts.dstTrackedDocId ?? opts.dstResultDocId ?? undefined
}

/** 옆 슬롯 동기화 가능 여부 (알약 진입 시 같은 부모 문서의 다른 방식 상태를 채워도 되는지).
 *  비어 있는 슬롯에만 true — 진행중·고른 파일·보고 있던 결과·다른 문서를 들고 있으면 false
 *  (예전 오염 재발 방지: 남의 슬롯을 리셋·납치하지 않는다). */
export function siblingSyncAllowed(
  s: { stage: string; docId: number | null; hasResult: boolean; hasPick: boolean },
  docId: number,
): boolean {
  if (s.hasPick || s.hasResult) return false
  switch (s.stage) {
    case 'uploading':
    case 'extracting':
    case 'summarizing':
    case 'loading':
    case 'error':
      return false
    default:
      break   // idle / awaiting 빈 슬롯만 아래로
  }
  if (s.docId != null && s.docId !== docId) return false
  return true
}

/** 문서별 진행중 작업 목록 (문서 목록 행의 실시간 뱃지용). 문서 미연결(업로드중)은 제외. */
export function jobsByDoc(jobs: JobInfo[]): Map<number, JobInfo[]> {
  const m = new Map<number, JobInfo[]>()
  for (const j of jobs) {
    if (!isPillJob(j) || j.document_id == null) continue
    const arr = m.get(j.document_id)
    if (arr) arr.push(j)
    else m.set(j.document_id, [j])
  }
  for (const arr of m.values()) arr.sort((a, b) => a.created_at - b.created_at)
  return m
}

/** WS 스냅샷 diff: 새 작업·상태 변경·문서 연결을 감지한다. prev 를 그 자리에서 갱신하고
 *  목록 새로고침이 필요하면 true (호출자가 쿨다운·탭 판단). */
export function jobsSnapshotDiff(prev: Map<string, string>, jobs: JobInfo[]): boolean {
  let changed = false
  const seen = new Set<string>()
  for (const j of jobs) {
    seen.add(j.job_id)
    const sig = `${j.status}|${j.document_id ?? ''}`
    if (prev.get(j.job_id) !== sig) {
      prev.set(j.job_id, sig)
      changed = true
    }
  }
  for (const id of [...prev.keys()]) if (!seen.has(id)) prev.delete(id)   // 스냅샷에서 빠진 건 조용히 정리
  return changed
}

/** 진행 단계 동사: 서버 작업 상태 그대로 */
export function stageVerb(j: Pick<JobInfo, 'status' | 'progress'>): string {
  if (j.status === 'queued' || j.status === 'waiting') return '대기중'
  if (j.status === 'uploading') return '업로드중'
  if (j.status === 'extracting') return '추출중'
  if (j.status === 'extracted') return '추출됨'
  if (j.status !== 'running') return '요약중'
  const s = j.progress?.stage
  if (s === 'uploading') return '업로드중'
  if (s === 'extracting') return '추출중'
  return '요약중'
}

/** 추출 단계별 짧은 문구 (Processing.tsx STEP_LABEL·EXTRACT_LABEL 과 같은 말) */
const STEP_TEXT: Record<string, string> = {
  convert: '변환중', text: '텍스트 읽는 중', ocr: '글자 인식중', figures: '그림·표 읽는 중',
}

/** 진행중 상태의 세부 문구: 변환중… 3/10쪽 · 요약중 2/8구간 · 요약중 1/3묶음 */
export function stageDetail(j: Pick<JobInfo, 'status' | 'progress'>): string {
  const v = stageVerb(j)
  const p = j.progress
  if (!p) return v
  if (v === '추출중' && p.step && STEP_TEXT[p.step]) {
    const unit = p.step === 'figures' ? '그림' : '쪽'
    const where = typeof p.page === 'number' && typeof p.pages === 'number' && p.pages > 0
      ? ` ${p.page}/${p.pages}${unit}` : ''
    return `${STEP_TEXT[p.step]}${where ? `…${where}` : '…'}`
  }
  if (v === '요약중') {
    // 요약 진행 (IF-02 ?stream=1 과 같은 형식): note 조각 메모 · section 구간 · final 최종 요약
    const n = typeof p.page === 'number' && typeof p.pages === 'number' && p.pages > 0 ? `${p.page}/${p.pages}` : ''
    if (p.step === 'section' && n) return `요약중 ${n}구간`
    if (p.step === 'note' && n) return `요약중 ${n}묶음`
    if (p.step === 'final') return '최종 요약 작성중'
    // 예전 형식 (sud-ws v0.25 서버)
    if (typeof p.section === 'number' && typeof p.sections === 'number' && p.sections > 0)
      return `요약중 ${p.section}/${p.sections}구간`
    if (typeof p.part === 'number' && typeof p.parts === 'number' && p.parts > 0)
      return `요약중 ${p.part}/${p.parts}묶음`
  }
  return v
}

/** 진행중 뱃지 문구: 실패 / 대기 N번째 / 세부 진행률 */
export function jobBadge(j: JobInfo, queueIndex: number): string {
  if (j.status === 'failed') return '실패'
  if (j.status === 'queued' || j.status === 'waiting') return queueIndex > 0 ? `대기 ${queueIndex + 1}번째` : '대기중'
  return stageDetail(j)
}

/** WS 수신 항목에서 화면에 쓸 대기열만 추림 (활성 우선, 생성순) */
export function visibleJobs(jobs: JobInfo[]): JobInfo[] {
  const act = jobs.filter(isPillJob).sort((a, b) => a.created_at - b.created_at)
  const done = jobs.filter((j) => !isPillJob(j) && (j.status === 'done' || j.status === 'failed'))
    .sort((a, b) => (b.finished_at ?? 0) - (a.finished_at ?? 0)).slice(0, 5)
  return [...act, ...done]
}
