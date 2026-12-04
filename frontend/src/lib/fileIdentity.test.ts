import { describe, expect, it } from 'vitest'
import type { JobInfo } from '../api/types'
import { findDuplicateJob, findInflightUpload, findWaitingReservation, hasWaitingReservation, identityHash, lookupInflightUpload, sha256Hex, trackInflightUpload } from './fileIdentity'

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

describe('identityHash (원본 기준 — 변환본 바이트 해시 금지)', () => {
  const doc = (over: object = {}) =>
    ({ document_id: 5, content_hash: 'h-doc', ...over } as unknown as import('../api/types').DocumentDetail)
  const converted = new File(['converted-bytes'], 'r.pdf', { type: 'application/pdf' })

  it('미리보기가 서버 원본이면 라이브 작업의 원본 해시를 쓴다 (변환본을 해시하지 않음)', async () => {
    const live = [j({ job_id: 'u', document_id: 5, status: 'extracting', content_hash: 'h-doc' })]
    expect(await identityHash(converted, 5, live, null)).toBe('h-doc')
  })

  it('라이브가 없으면 저장 결과의 원본 해시를 쓴다', async () => {
    expect(await identityHash(converted, 5, [], doc())).toBe('h-doc')
  })

  it('문서 ID가 다르면 저장 결과를 쓰지 않고 null', async () => {
    expect(await identityHash(converted, 6, [], doc())).toBeNull()
  })

  it('원본 해시를 모르면 변환본을 해시하지 않고 null', async () => {
    expect(await identityHash(converted, 5, [], null)).toBeNull()
  })

  it('고른 로컬 파일은 그 바이트를 해시한다', async () => {
    expect(await identityHash(new File(['abc'], 'a.pdf'), null, [], null)).toBe(
      'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  })

  it('파일도 문서도 없으면 null', async () => {
    expect(await identityHash(null, null, [], null)).toBeNull()
  })
})

describe('inflight upload 추적 (서버 발급 job_id 전파)', () => {
  const live = (over: Partial<JobInfo> = {}): JobInfo[] => [j({ job_id: 'u1', status: 'uploading', ...over })]

  it('스냅샷에 있으면 그 작업으로 따라간다', () => {
    const m = new Map()
    trackInflightUpload(m, 'h', { jobId: 'u1', mode: 'default', since: Date.now() })
    const got = lookupInflightUpload(m, 'h', live(), 'default')
    expect(got).toEqual({ kind: 'follow', job: live()[0] })
  })

  it('스냅샷 전이면 ID로 바로 따라간다', () => {
    const m = new Map()
    trackInflightUpload(m, 'h', { jobId: 'u9', mode: 'default', since: Date.now() })
    expect(lookupInflightUpload(m, 'h', [], 'default')).toEqual({ kind: 'track', jobId: 'u9' })
  })

  it('끝난 작업은 정리하고 null (재시작은 별개 등록)', () => {
    const m = new Map()
    trackInflightUpload(m, 'h', { jobId: 'u1', mode: 'default', since: Date.now() })
    expect(lookupInflightUpload(m, 'h', live({ job_id: 'u1', status: 'done' }), 'default')).toBeNull()
    expect(m.has('h')).toBe(false)
  })

  it('기한이 지난 기록은 버린다', () => {
    const m = new Map()
    trackInflightUpload(m, 'h', { jobId: 'u1', mode: 'default', since: Date.now() - 20 * 60 * 1000 })
    expect(lookupInflightUpload(m, 'h', [], 'default')).toBeNull()
    expect(m.has('h')).toBe(false)
  })

  it('상한을 넘으면 오래된 것부터 버린다', () => {
    const m = new Map()
    for (let i = 0; i < 30; i++) trackInflightUpload(m, `h${i}`, { jobId: `u${i}`, mode: 'default', since: Date.now() })
    expect(m.size).toBeLessThanOrEqual(24)
    expect(m.has('h0')).toBe(false)
    expect(m.has('h29')).toBe(true)
  })

  it('다른 방식 요청은 막지 않고 null (구간별은 대기열 경로로)', () => {
    const m = new Map()
    trackInflightUpload(m, 'h', { jobId: 'u1', mode: 'default', since: Date.now() })
    expect(lookupInflightUpload(m, 'h', live(), 'sections')).toBeNull()
    expect(m.has('h')).toBe(true)
  })
})
