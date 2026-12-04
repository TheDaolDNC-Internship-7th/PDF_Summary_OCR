// 파일 내용 기준 중복 판정 (ID 개념 — 파일명 무관).
// 이름으로 "누구"를 판단하던 run() 중복 방지를 대체한다:
// 동명이인(내용 다름)은 남의 작업에 붙지 않고, 이름만 바꿔 올리면 같은 작업으로 붙는다.
import type { DocumentDetail, JobInfo, SummaryMode } from '../api/types'
import { isPillJob } from './jobs'

/** 파일 내용 SHA-256 hex. 서버의 업로드 해시와 같은 값이다. */
export async function sha256Hex(data: Blob): Promise<string> {
  const buf = await data.arrayBuffer()
  const digest = await crypto.subtle.digest('SHA-256', buf)
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('')
}

/** 같은 내용으로 진행중인 작업 1건 (먼저 만든 것). 없으면 null.
 *  끝난 작업(done/failed)은 대상이 아니다 — 완료 후 다시 올리는 건 새 등록이다. */
export function findDuplicateJob(jobs: JobInfo[], contentHash: string): JobInfo | null {
  if (!contentHash) return null
  const cands = jobs.filter((j) => isPillJob(j) && j.content_hash != null && j.content_hash === contentHash)
  if (cands.length === 0) return null
  cands.sort((a, b) => a.created_at - b.created_at)
  return cands[0]
}

/** 문서 미확정 진행중 업로드 1건 (pre-link 가능). 문서가 이미 연결됐거나 없으면 null. */
export function findInflightUpload(jobs: JobInfo[], contentHash: string | null): JobInfo | null {
  if (!contentHash) return null
  const dupe = findDuplicateJob(jobs, contentHash)
  return dupe && dupe.document_id == null ? dupe : null
}

/** 같은 내용·방식의 문서 미확정 대기 예약 1건. 없으면 null (연타 중복 pre-link 방지용) */
export function findWaitingReservation(jobs: JobInfo[], contentHash: string | null, mode: SummaryMode): JobInfo | null {
  if (!contentHash) return null
  return jobs.find((j) => j.status === 'waiting' && j.document_id == null
    && j.mode === mode && j.content_hash === contentHash) ?? null
}

/** 같은 내용·방식의 문서 미확정 대기 예약이 이미 있으면 true (연타 중복 pre-link 방지) */
export function hasWaitingReservation(jobs: JobInfo[], contentHash: string | null, mode: SummaryMode): boolean {
  return findWaitingReservation(jobs, contentHash, mode) != null
}

/** 진행중 업로드 추적표 항목. 서버가 발급한 작업 ID를 파일 해시로 묶어 둔다 —
 *  같은 파일의 연타·재시도는 스냅샷을 기다리지 않고 이 ID로 바로 따라간다 (재등록 금지).
 *  키 자체는 클라이언트가 만드는 게 아니라 서버 응답(job_id)에서만 채운다. */
export interface InflightUpload { jobId: string; mode: SummaryMode; since: number }

const INFLIGHT_TTL_MS = 15 * 60 * 1000   // 멈춤 감지(stuck_timeout)와 같은 체감 상한
const INFLIGHT_MAX = 24                  // 추적표 상한 (넘으면 가장 오래된 것부터 버린다)

/** 진행중 업로드 기록. 같은 해시가 있으면 갱신하고, 넘치면 오래된 것부터 버린다. */
export function trackInflightUpload(inflight: Map<string, InflightUpload>, fileHash: string,
  entry: InflightUpload): void {
  inflight.delete(fileHash)   // 갱신이면 맨 뒤로 (LRU 순)
  inflight.set(fileHash, entry)
  while (inflight.size > INFLIGHT_MAX) {
    const oldest = inflight.keys().next()
    if (oldest.done) break
    inflight.delete(oldest.value)
  }
}

/** 현재 화면 파일의 동일성 ID. 미리보기가 서버 원본(변환본 포함)이면 그 문서의
 *  content_hash(원본 바이트 기준)를 쓰고, 변환본 바이트를 직접 해시하지 않는다.
 *  고른 로컬 파일이면 그 바이트를 해시한다. 없으면 null. */
export async function identityHash(
  file: File | null,
  previewDocId: number | null,
  liveJobs: JobInfo[],
  result: DocumentDetail | null,
): Promise<string | null> {
  if (previewDocId != null) {
    const live = liveJobs.find((j) => j.document_id === previewDocId && j.content_hash != null)
    if (live?.content_hash) return live.content_hash
    if (result && result.document_id === previewDocId && result.content_hash) return result.content_hash
    return null   // 변환본 바이트 해시는 쓰지 않는다 (원본 기준으로만 판정)
  }
  if (!file) return null
  try { return await sha256Hex(file) } catch { return null }
}

/** 진행중 업로드 조회: {follow: 스냅샷에 있으면 그 작업으로} | {track: 스냅샷 전이면 ID로 바로 따라감} | null.
 *  끝났거나 사라진 작업이면 정리하고 null (재시작은 별개 등록). 기한이 지난 기록도 버린다.
 *  같은 파일의 다른 방식 요청은 막지 않는다 — 추적 항목의 방식과 요청 방식이 다르면 null. */
export function lookupInflightUpload(
  inflight: Map<string, InflightUpload>,
  fileHash: string | null,
  liveJobs: JobInfo[],
  mode: SummaryMode,
): { kind: 'follow'; job: JobInfo } | { kind: 'track'; jobId: string } | null {
  if (!fileHash) return null
  const entry = inflight.get(fileHash)
  if (!entry) return null
  if (Date.now() - entry.since > INFLIGHT_TTL_MS) { inflight.delete(fileHash); return null }
  if (entry.mode !== mode) return null   // 다른 방식 요청은 기존 중복·대기열 경로로 (막지 않음)
  const live = liveJobs.find((j) => j.job_id === entry.jobId)
  if (live) {
    if (live.status === 'done' || live.status === 'failed' || !isPillJob(live)) {
      inflight.delete(fileHash)   // 끝난 작업 — 재시작은 별개 등록
      return null
    }
    return { kind: 'follow', job: live }
  }
  return { kind: 'track', jobId: entry.jobId }   // 스냅샷 전 — 서버 발급 ID로 바로 따라간다
}
