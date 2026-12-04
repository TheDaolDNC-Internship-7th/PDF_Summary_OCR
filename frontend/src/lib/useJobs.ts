// 요약 작업 실시간 상태. WS 우선 수신 (지시 6).
// 예전엔 2초 폴링이 뼈대·WS가 가속이었으나, 같은 스냅샷을 두 길로 받으면
// 타이밍이 어긋나 화면이 어긋나 보였다. 붙어 있을 땐 WS 한 길로만 받고,
// 끊겼을 땐 HTTP 로 같은 스냅샷을 메운다 (둘 중 하나만 그린다 — 표시 발산 없음).
// WS가 끊기면 재연결로 버틴다.
import { useSyncExternalStore } from 'react'
import { ApiError, api, toApiError } from '../api/client'
import { MSG } from '../messages'
import type { JobInfo, JobListResponse } from '../api/types'
import { POLICY } from './policy'

export interface JobsSnapshot { jobs: JobInfo[]; totalActive: number; connected: boolean }

function wsUrl(): string | null {
  try {
    if (typeof location === 'undefined') return 'ws://127.0.0.1:8000/api/ws/jobs'
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
    return `${proto}//${location.hostname}:8000/api/ws/jobs`
  } catch {
    return null
  }
}

let state: JobsSnapshot = { jobs: [], totalActive: 0, connected: false }
const listeners = new Set<() => void>()
/** 차례를 받은 상태 (실행 기한 측정 대상). 대기(queued/waiting) 중엔 기한이 안 닳는다 — 서버와 같은 기준 */
const ACTIVE_TURN = new Set<JobInfo['status']>(['uploading', 'extracting', 'running'])

interface Waiter {
  resolve: (j: JobInfo) => void
  reject: (e: ApiError) => void
  timeoutMs: number
  running: boolean    // 차례를 받았으면 true — 이때부터 실행 기한이 잰다
  timer?: ReturnType<typeof setTimeout>
}

const waiters = new Map<string, Waiter>()

function rearm(id: string, w: Waiter) {
  if (w.timer !== undefined) clearTimeout(w.timer)
  w.timer = setTimeout(() => {
    waiters.delete(id)
    w.reject(new ApiError(MSG['MSG-04'], 'MSG-04', 'TIMEOUT', '제한 시간 초과'))
  }, w.timeoutMs)
}

let ws: WebSocket | null = null
let retryTimer: ReturnType<typeof setTimeout> | null = null
let retryDelay: number = POLICY.wsRetryBaseMs

function emit() { listeners.forEach((l) => l()) }
function findJob(id: string) { return state.jobs.find((j) => j.job_id === id) }

function applySnapshot(jobs: JobInfo[] | undefined, totalActive: number | undefined, markConnected = true) {
  // 응답 모양이 예상과 다르면(작업 API 가 없는 백엔드 등) 빈 목록으로 — 화면 전체가 멈추지 않게 (병합 후 e2e 에서 발견)
  // HTTP 백업 경로(markConnected=false)에서는 연결 표시를 바꾸지 않는다 — WS가 살아나면 그쪽이 덮는다
  state = {
    jobs: Array.isArray(jobs) ? jobs : [],
    totalActive: typeof totalActive === 'number' ? totalActive : 0,
    connected: markConnected ? true : state.connected,
  }
  emit()
  settleWaiters()
}

/** WS가 끊긴 동안 HTTP 로 스냅샷을 메운다 (알약·완료 대기가 멈추지 않게).
 *  붙어 있을 땐 돌지 않는다. 보는 이·기다리는 이가 없으면 요청도 보내지 않는다. */
let backupTimer: ReturnType<typeof setInterval> | null = null
function ensureBackup() {
  if (backupTimer) return
  backupTimer = setInterval(() => {
    if (state.connected) return
    if (listeners.size === 0 && waiters.size === 0) return
    let p: unknown
    try {
      p = api.jobs()
    } catch { return }
    void Promise.resolve(p as Promise<JobListResponse>).then(
      (r) => {
        if (r && Array.isArray((r as JobListResponse).items)) {
          applySnapshot((r as JobListResponse).items, (r as JobListResponse).total_active, false)
        }
      },
      () => { /* 다음 틱에 재시도 */ },
    )
  }, POLICY.jobsBackupMs)
}

function settleWaiters() {
  for (const [id, w] of [...waiters]) {
    const j = findJob(id)
    if (!j) continue
    if (j.status === 'done' || j.status === 'failed') {
      if (w.timer !== undefined) clearTimeout(w.timer)
      waiters.delete(id)
      w.resolve(j)
    } else if (!w.running && ACTIVE_TURN.has(j.status)) {
      // 차례를 받으면 실행 기한이 새로 잰다 — 대기 시간은 안 까먹는다 (서버와 같은 기준)
      w.running = true
      rearm(id, w)
    }
  }
}

function scheduleRetry() {
  if (retryTimer) clearTimeout(retryTimer)
  retryTimer = setTimeout(() => { retryTimer = null; connect() }, retryDelay)
  retryDelay = Math.min(retryDelay * 2, POLICY.wsRetryMaxMs)
}

function connect() {
  // 닫힘·닫는 중인 소켓을 들고 있으면 버리고 다시 붙는다.
  // 반쯤 끊긴(half-open) 소켓은 readyState 로 못 잡으므로, 그 동안의 표시는 HTTP 백업이 메운다.
  if (ws && ws.readyState !== WebSocket.CLOSING && ws.readyState !== WebSocket.CLOSED) return
  if (ws) {
    ws = null
  }
  const url = wsUrl()
  if (!url) return
  try {
    ws = new WebSocket(url)
  } catch {
    ws = null
    scheduleRetry()
    return
  }
  ws.onopen = () => {
    if (!ws) return
    retryDelay = POLICY.wsRetryBaseMs
    state = { ...state, connected: true }
    emit()
    ws.send(JSON.stringify({ watch: 'all' }))
  }
  ws.onmessage = (e) => {
    try {
      const m = JSON.parse(String(e.data)) as { type: string; total_active: number; jobs: JobInfo[] }
      if (m.type !== 'jobs' || !Array.isArray(m.jobs)) return
      applySnapshot(m.jobs, m.total_active)
    } catch { /* 깨진 프레임 무시 */ }
  }
  const down = () => {
    ws = null
    state = { ...state, connected: false }
    emit()
    scheduleRetry()
  }
  ws.onclose = down
  ws.onerror = () => { try { ws?.close() } catch { /* 무시 */ } }
}

/** 작업 완료(done/failed)까지 기다린다. WS 스냅샷으로 풀리고, 타임아웃이면 MSG-04 로 reject.
 *  타이머는 차례를 받은 뒤부터 잰다 — 대기 중에 끊지 않는다. 서버 취소는 호출자가 판단한다. */
export function waitForJob(jobId: string, timeoutMs: number): Promise<JobInfo> {
  const cur = findJob(jobId)
  if (cur && (cur.status === 'done' || cur.status === 'failed')) return Promise.resolve(cur)
  connect()
  ensureBackup()   // WS가 죽어 있어도 완료를 놓치지 않게 (표시는 백업 스냅샷으로 같이 메워짐)
  return new Promise<JobInfo>((resolve, reject) => {
    const w: Waiter = {
      resolve, reject, timeoutMs,
      running: cur !== undefined && ACTIVE_TURN.has(cur.status),
    }
    rearm(jobId, w)
    waiters.set(jobId, w)
  })
}

/** 업로드 작업이 문서와 연결될 때까지 기다린다 (HTTP 폴링, WS 무관).
 *  실패·소멸·타임아웃이면 reject. 서버 취소는 호출자가 판단한다. onTick 은 폴링할 때마다 최신 job 으로 부른다. */
export async function waitForJobLink(jobId: string, timeoutMs: number,
  onTick?: (j: JobInfo) => void): Promise<JobInfo> {
  let t0 = Date.now()
  let running = false   // 차례(uploading/extracting)를 받으면 실행 기한이 새로 잰다
  for (;;) {
    let j: JobInfo
    try {
      j = await api.job(jobId)
    } catch (e) {
      const err = e as { code?: string }
      if (err?.code === 'HTTP_404' || err?.code === 'NOT_FOUND') throw e
      if (Date.now() - t0 > timeoutMs) throw e
      await new Promise((r) => setTimeout(r, POLICY.linkPollMs))
      continue
    }
    if (!running && ACTIVE_TURN.has(j.status)) {
      running = true
      t0 = Date.now()
    }
    try { onTick?.(j) } catch { /* 무시 */ }
    if (j.status === 'failed' || j.error) {
      throw toApiError({ response: { data: { error: j.error ?? undefined }, status: 502 } }, 'MSG-04')
    }
    if (j.document_id != null) return j
    if (Date.now() - t0 > timeoutMs) {
      throw new ApiError(MSG['MSG-04'], 'MSG-04', 'TIMEOUT', '제한 시간 초과')
    }
    await new Promise((r) => setTimeout(r, POLICY.linkPollMs))
  }
}

function subscribe(l: () => void): () => void {
  listeners.add(l)
  connect()
  ensureBackup()
  return () => { listeners.delete(l) }
}

function getSnapshot(): JobsSnapshot { return state }

export function useJobs(): JobsSnapshot {
  return useSyncExternalStore(subscribe, getSnapshot, getSnapshot)
}
