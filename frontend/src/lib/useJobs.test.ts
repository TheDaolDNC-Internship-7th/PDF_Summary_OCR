import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { waitForJob, waitForJobLink } from './useJobs'
import type { JobInfo } from '../api/types'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  api: { job: vi.fn(), jobs: vi.fn(), activeJob: vi.fn() },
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
  job_id: 'j1', document_id: 1, file_name: 'r.pdf', mode: 'default', llm: 'local',
  status: 'queued', progress: null, result: null, error: null,
  created_at: 1, started_at: null, finished_at: null, ...over,
})

describe('useJobs channel (WS 일원화)', () => {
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

  it('타임아웃이면 MSG-04 로 reject', async () => {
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
})
