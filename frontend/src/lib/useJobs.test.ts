import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { waitForJob, waitForJobLink } from './useJobs'
import type { JobInfo } from '../api/types'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  api: { job: vi.fn(), jobs: vi.fn(), activeJob: vi.fn(), cancelJob: vi.fn() },
}))
const apiJob = api.job as unknown as ReturnType<typeof vi.fn>

class FakeSocket {
  static last: FakeSocket | null = null
  onopen: (() => void) | null = null
  onmessage: ((e: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  sent: string[] = []
  url: string
  constructor(url: string) { this.url = url; FakeSocket.last = this }
  send(s: string) { this.sent.push(s) }
  close() { this.onclose?.() }
  open() { this.onopen?.() }
  push(msg: unknown) { this.onmessage?.({ data: JSON.stringify(msg) }) }
}

const job = (over: Partial<JobInfo> = {}): JobInfo => ({
  job_id: 'j1', document_id: 1, file_name: 'r.pdf', content_hash: null, mode: 'default', llm: 'local',
  status: 'queued', progress: null, result: null, error: null,
  created_at: 1, queued_at: null, started_at: null, finished_at: null, ...over,
})

describe('useJobs channel (WS 우선 + HTTP 백업)', () => {
  afterEach(() => { vi.unstubAllGlobals(); FakeSocket.last = null })

  it('스냅샷의 done 으로 완료 대기가 풀린다', async () => {
    vi.stubGlobal('WebSocket', FakeSocket as unknown as typeof WebSocket)
    const p = waitForJob('w1', 2000)
    const s = FakeSocket.last
    expect(s?.url).toContain('/api/ws/jobs')
    s!.open()
    expect(s!.sent).toEqual([JSON.stringify({ watch: 'all' })])
    s!.push({ type: 'jobs', total_active: 1, jobs: [job({ job_id: 'w1', status: 'running' })] })
    s!.push({ type: 'jobs', total_active: 0, jobs: [job({ job_id: 'w1', status: 'done' })] })
    await expect(p).resolves.toMatchObject({ job_id: 'w1', status: 'done' })
  })

  it('타임아웃이면 MSG-04 로 reject (서버 취소는 보고 있는 화면이 판단)', async () => {
    vi.stubGlobal('WebSocket', FakeSocket as unknown as typeof WebSocket)
    FakeSocket.last = null
    await expect(waitForJob('wx-never', 30)).rejects.toMatchObject({ msgId: 'MSG-04' })
  })

  it('waitForJobLink: 문서 연결되면 resolve, 실패면 reject', async () => {
    apiJob.mockReset()
    apiJob
      .mockResolvedValueOnce(job({ job_id: 'l1', document_id: null, status: 'extracting' }))
      .mockResolvedValueOnce(job({ job_id: 'l1', document_id: 9, status: 'extracting' }))
    const ticks: Array<number | null> = []
    const r = await waitForJobLink('l1', 2000, (j) => { ticks.push(j.document_id) })
    expect(r.document_id).toBe(9)
    expect(ticks).toEqual([null, 9])
    apiJob.mockReset()
    apiJob.mockResolvedValue(job({ job_id: 'l2', document_id: null, status: 'failed',
      error: { code: 'X', msg_id: null, message: 'm' } }))
    await expect(waitForJobLink('l2', 200)).rejects.toBeTruthy()
  }, 10000)

  it('차례를 받으면 타임아웃이 리셋된다 (대기 시간은 안 까먹음)', async () => {
    vi.useFakeTimers()
    try {
      vi.stubGlobal('WebSocket', FakeSocket as unknown as typeof WebSocket)
      vi.resetModules()   // useJobs 모듈 상태(이전 테스트 소켓·타이머)와 격리
      const fresh = await import('./useJobs')
      const p = fresh.waitForJob('w2', 1000)
      const s = FakeSocket.last
      expect(s).not.toBeNull()
      s!.open()
      let settled: 'pending' | 'ok' | 'err' = 'pending'
      p.then(() => { settled = 'ok' }, () => { settled = 'err' })
      s!.push({ type: 'jobs', total_active: 1, jobs: [job({ job_id: 'w2', status: 'queued', created_at: 1 })] })
      await vi.advanceTimersByTimeAsync(900)
      expect(settled).toBe('pending')
      s!.push({ type: 'jobs', total_active: 1, jobs: [job({ job_id: 'w2', status: 'running', created_at: 1, started_at: 2 })] })
      await vi.advanceTimersByTimeAsync(900)
      expect(settled).toBe('pending')   // 리셋됐으므로 등록 후 1800ms 시점에도 살아있음
      await vi.advanceTimersByTimeAsync(200)
      await expect(p).rejects.toMatchObject({ msgId: 'MSG-04' })
      expect(settled).toBe('err')
    } finally {
      vi.useRealTimers()
    }
  })

  it('WS가 죽어도 HTTP 백업으로 완료를 감지한다', async () => {
    vi.useFakeTimers()
    try {
      vi.stubGlobal('WebSocket', FakeSocket as unknown as typeof WebSocket)
      vi.resetModules()   // useJobs 모듈 상태(이전 테스트 소켓·타이머)와 격리
      const fresh = await import('./useJobs')
      const client = await import('../api/client')
      const jobsMock = client.api.jobs as unknown as ReturnType<typeof vi.fn>
      jobsMock.mockResolvedValue({ items: [job({ job_id: 'w9', status: 'done' })], total_active: 0 })
      const p = fresh.waitForJob('w9', 10000)
      // 소켓은 끝내 열리지 않음 (WS dead) — 그래도 백업 폴링이 끝을 본다
      await vi.advanceTimersByTimeAsync(3000)
      await expect(p).resolves.toMatchObject({ job_id: 'w9', status: 'done' })
    } finally {
      vi.useRealTimers()
    }
  })

  it('waitForJobLink: 차례를 받으면 타임아웃이 리셋된다', async () => {
    apiJob.mockReset()
    apiJob
      .mockResolvedValueOnce(job({ job_id: 'l3', document_id: null, status: 'waiting' }))
      .mockResolvedValueOnce(job({ job_id: 'l3', document_id: null, status: 'uploading' }))
      .mockResolvedValue(job({ job_id: 'l3', document_id: null, status: 'extracting' }))
    // 리셋이 없으면 3번째 폴링에서 끊긴다 (t=2000 > 1500). 4번째 폴링까지 가면 리셋된 것.
    await expect(waitForJobLink('l3', 1500)).rejects.toMatchObject({ msgId: 'MSG-04' })
    expect(apiJob.mock.calls.length).toBeGreaterThanOrEqual(4)
  }, 10000)
})
