// 파일 내용 기준 중복 판정 (ID 개념 — 파일명 무관).
// 이름으로 "누구"를 판단하던 run() 중복 방지를 대체한다:
// 동명이인(내용 다름)은 남의 작업에 붙지 않고, 이름만 바꿔 올리면 같은 작업으로 붙는다.
import type { JobInfo, SummaryMode } from '../api/types'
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
