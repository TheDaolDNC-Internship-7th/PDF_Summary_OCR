import { describe, expect, it } from 'vitest'
import type { JobInfo } from '../api/types'
import { findDuplicateJob, findInflightUpload, findWaitingReservation, hasWaitingReservation, sha256Hex } from './fileIdentity'

const j = (over: Partial<JobInfo> = {}): JobInfo => ({
  job_id: 'a', document_id: 1, file_name: 'r.pdf', content_hash: null, mode: 'default', llm: 'local',
  status: 'queued', progress: null, result: null, error: null,
  created_at: 1, queued_at: null, started_at: null, finished_at: null, ...over,
})

describe('fileIdentity (내용 해시 중복 판정)', () => {
  it('SHA-256 표준 벡터', async () => {
    // "abc" 의 SHA-256 (FIPS 180-4 예제)
    expect(await sha256Hex(new Blob(['abc']))).toBe(
      'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  })

  it('같은 해시의 진행중 작업에 붙는다 (이름 무관)', () => {
    const rows = [
      j({ job_id: 'x', file_name: '다른이름.pdf', content_hash: 'h1', created_at: 5 }),
      j({ job_id: 'y', file_name: 'r.pdf', content_hash: 'h2', created_at: 1 }),
    ]
    expect(findDuplicateJob(rows, 'h1')?.job_id).toBe('x')
    expect(findDuplicateJob(rows, 'h2')?.job_id).toBe('y')
  })

  it('끝난 작업·빈 해시는 대상 아님', () => {
    expect(findDuplicateJob([j({ job_id: 'd', status: 'done', content_hash: 'h' })], 'h')).toBeNull()
    expect(findDuplicateJob([j({ content_hash: 'h' })], '')).toBeNull()
    expect(findDuplicateJob([j({ job_id: 'q', content_hash: null })], 'h')).toBeNull()
    expect(findDuplicateJob([], 'h')).toBeNull()
  })

  it('여러 개면 먼저 만든 것', () => {
    const rows = [
      j({ job_id: 'b', content_hash: 'h', created_at: 9 }),
      j({ job_id: 'a', content_hash: 'h', created_at: 2 }),
    ]
    expect(findDuplicateJob(rows, 'h')?.job_id).toBe('a')
  })
})

describe('findInflightUpload (문서 미확정 업로드 — pre-link 대상)', () => {
  it('추출중·문서 미연결이면 그 작업을 돌려준다', () => {
    const rows = [j({ job_id: 'u', status: 'extracting', document_id: null, content_hash: 'h' })]
    expect(findInflightUpload(rows, 'h')?.job_id).toBe('u')
  })
  it('문서가 이미 연결됐으면 null (바로 등록 경로로 간다)', () => {
    const rows = [j({ job_id: 'u', status: 'running', document_id: 7, content_hash: 'h' })]
    expect(findInflightUpload(rows, 'h')).toBeNull()
  })
  it('끝난 작업·빈 해시는 null', () => {
    expect(findInflightUpload([j({ job_id: 'd', status: 'done', document_id: null, content_hash: 'h' })], 'h')).toBeNull()
    expect(findInflightUpload([j({ job_id: 'u', status: 'extracting', document_id: null, content_hash: 'h' })], '')).toBeNull()
    expect(findInflightUpload([j({ job_id: 'u', status: 'extracting', document_id: null, content_hash: 'h' })], null)).toBeNull()
  })
})

describe('hasWaitingReservation (연타 중복 pre-link 방지)', () => {
  const waiting = (over: Partial<JobInfo> = {}) => j({
    status: 'waiting', document_id: null, mode: 'sections', content_hash: 'h', ...over,
  })
  it('같은 내용·방식의 문서 미확정 대기가 있으면 true', () => {
    expect(hasWaitingReservation([waiting()], 'h', 'sections')).toBe(true)
  })
  it('findWaitingReservation 은 그 작업을 돌려준다', () => {
    const w = waiting({ job_id: 's1' })
    expect(findWaitingReservation([w], 'h', 'sections')?.job_id).toBe('s1')
    expect(findWaitingReservation([waiting()], 'h', 'default')).toBeNull()
    expect(findWaitingReservation([waiting()], null, 'sections')).toBeNull()
  })
  it('방식·내용·연결이 다르면 false', () => {
    expect(hasWaitingReservation([waiting()], 'h', 'default')).toBe(false)
    expect(hasWaitingReservation([waiting()], 'other', 'sections')).toBe(false)
    expect(hasWaitingReservation([waiting({ document_id: 7, status: 'queued' })], 'h', 'sections')).toBe(false)
    expect(hasWaitingReservation([waiting({ status: 'running' })], 'h', 'sections')).toBe(false)
    expect(hasWaitingReservation([waiting()], '', 'sections')).toBe(false)
    expect(hasWaitingReservation([], 'h', 'sections')).toBe(false)
  })
})
