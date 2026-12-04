// Axios 공통 인스턴스 + API 함수. 오류 응답은 여기 한 곳에서 화면 메시지(MSG)로 바꾼다 (화면 정의서 4장).
import axios, { AxiosError } from 'axios'
import { MSG, type MsgId } from '../messages'
import { POLICY } from '../lib/policy'
import type {
  ClientConfig, DeleteResponse, DocumentDetail, JobInfo, JobListResponse, ListResponse, ReindexResponse, SimilarResponse,
  StageAccepted, SummaryMode, UploadAccepted,
} from './types'

export const http = axios.create({ baseURL: '/api' })

/** 사용자에게 보여줄 오류. msgId 가 있으면 MSG 정의 문구를 쓴다. */
export class ApiError extends Error {
  msgId: MsgId | null
  code: string
  detail: string
  constructor(message: string, msgId: MsgId | null, code: string, detail = '') {
    super(message)
    this.msgId = msgId
    this.code = code
    this.detail = detail
  }
}

interface ErrorBody { error?: { code?: string; msg_id?: string | null; message?: string; detail?: string } }

export function toApiError(err: unknown, fallback: MsgId = 'MSG-04'): ApiError {
  if (err instanceof ApiError) return err
  if (axios.isCancel(err)) return new ApiError(MSG['MSG-04'], 'MSG-04', 'CANCELED')
  const ax = err as AxiosError<ErrorBody>
  if (ax.code === 'ECONNABORTED' || ax.code === 'ETIMEDOUT') {
    // 어느 단계의 시간 초과인지는 호출한 쪽이 안다 (업로드·추출 = MSG-03, 요약 = MSG-04)
    return new ApiError(MSG[fallback], fallback, 'TIMEOUT', '제한 시간 초과')
  }
  // 스트리밍 업로드는 응답을 문자열로 받으므로 오류 본문도 먼저 JSON 으로 읽는다
  let data = ax.response?.data as ErrorBody | string | undefined
  if (typeof data === 'string') {
    try { data = JSON.parse(data) as ErrorBody } catch { data = undefined }
  }
  // 응답이 없거나, 개발 서버 프록시가 백엔드에 연결하지 못한 경우 → 서버 연결 실패
  if (!ax.response || (ax.response.status >= 502 && ax.response.status <= 504 && !data?.error)) {
    return new ApiError(MSG['MSG-05'], 'MSG-05', 'NETWORK')
  }
  const e = data?.error
  const msgId = (e?.msg_id ?? null) as MsgId | null
  const message = msgId && msgId !== 'MSG-02' ? MSG[msgId] : e?.message ?? MSG[fallback]
  return new ApiError(message, msgId, e?.code ?? `HTTP_${ax.response.status}`, e?.detail ?? '')
}

async function call<T>(p: Promise<{ data: T }>, fallback?: MsgId): Promise<T> {
  try {
    return (await p).data
  } catch (err) {
    throw toApiError(err, fallback)
  }
}

export const api = {
  config: () => call<ClientConfig>(http.get('/config')),

  /** IF-01 업로드 접수 (202 즉시 반환). 추출·요약은 서버 워커가 순차 처리하고,
   *  진행률은 WS·작업 조회 폴링으로 따라간다 (업로드 HTTP 자체는 파일 전송만 한다).
   *  mode 는 접수 때 확정 — 추출 완료 후 서버가 이 방식으로 바로 요약까지 간다. */
  upload: (file: File, opts: { onProgress?: (pct: number) => void; onUploaded?: () => void; timeoutMs?: number; signal?: AbortSignal;
                              mode?: SummaryMode }) => {
    const form = new FormData()
    form.append('file', file)
    form.append('mode', opts.mode ?? 'default')
    // 그림 속 글자 읽기는 서버 기본값(켬)을 따른다 (v0.16 화면 선택 제거)
    const onUploadProgress = (e: { loaded: number; total?: number }) => {
      const pct = e.total ? Math.round((e.loaded / e.total) * 100) : 0
      opts.onProgress?.(pct)
      if (e.total && e.loaded >= e.total) opts.onUploaded?.()
    }
    return call<UploadAccepted>(http.post('/documents', form, { timeout: opts.timeoutMs, signal: opts.signal, onUploadProgress }), 'MSG-03')
  },

  /** 전송 적재: 파일 선택 시점에 바이트만 먼저 올린다 (작업 미등록 — 워커 큐에 안 들어감).
   *  시작하기는 processStaged 로 처리만 트리거한다. 전송과 워커 큐의 완전 분리. */
  stage: (file: File, opts: { timeoutMs?: number; signal?: AbortSignal } = {}) => {
    const form = new FormData()
    form.append('file', file)
    return call<StageAccepted>(http.post('/documents/stage', form, { timeout: opts.timeoutMs, signal: opts.signal }), 'MSG-03')
  },
  /** 적재된 전송의 처리 시작 (202 즉시 반환). 추출·요약은 서버 워커가 순차 처리한다. */
  processStaged: (uploadId: string, mode: SummaryMode) =>
    call<UploadAccepted>(http.post('/documents/process', { upload_id: uploadId, mode },
      { timeout: POLICY.apiTimeoutMs }), 'MSG-04'),
  /** 적재된 전송 취소 (파일 다시 고르기·홈 이동 시 — 서버 파일까지 지움. 실패해도 무시) */
  unstage: (uploadId: string) =>
    call<{ cancelled: boolean }>(http.delete(`/documents/stage/${uploadId}`)),
  /** 요약 작업 큐 (재요약·방식 변경용). 등록 후 즉시 반환, WS로 완료를 본다.
   *  문서 확정 전이면 uploadJobId 로 미리 대기열에 올린다 (추출 중에도 알약 대기로 바로 보임 — 연결되면 요약 대기열로 풀림). */
  createJob: (opts: { documentId?: number; uploadJobId?: string; mode?: SummaryMode } = {}) =>
    call<JobInfo>(http.post('/jobs', {
      document_id: opts.documentId ?? null, upload_job_id: opts.uploadJobId ?? null,
      llm: 'local', mode: opts.mode ?? 'default',
    }, { timeout: POLICY.apiTimeoutMs }), 'MSG-04'),
  /** 따라가기용 최종 요약 꼬리: since 이후 새 글자만. WS 0.5초·폴링 2초 뭉텅이를 메운다 */
  jobDraftTail: (jobId: string, since: number, opts: { timeoutMs?: number; signal?: AbortSignal } = {}) =>
    call<{ text: string; len: number; done: boolean }>(
      http.get(`/jobs/${jobId}/draft-tail`, { params: { since }, timeout: opts.timeoutMs, signal: opts.signal })),
  jobs: () => call<JobListResponse>(http.get('/jobs')),
  job: (jobId: string) => call<JobInfo>(http.get(`/jobs/${jobId}`, { timeout: POLICY.apiTimeoutMs })),
  /** 작업 취소 (타임아웃 후 best-effort 호출 — 이미 끝났으면 cancelled=false) */
  cancelJob: (jobId: string) =>
    call<{ cancelled: boolean }>(http.delete(`/jobs/${jobId}`)),
  /** 문서의 진행중 작업. mode 를 주면 그 방식만 본다 — 같은 문서의 다른 방식이 나란히 돌 때 남의 작업을 따라가 같은 화면을 보여주는 오염 방지 */
  activeJob: (docId: number, mode?: SummaryMode | null) => call<JobInfo | null>(
    http.get(`/documents/${docId}/active-job`, { params: { mode: mode ?? undefined }, timeout: POLICY.apiTimeoutMs })),

  /** IF-03 문서 목록·검색 */
  list: (q: string, page: number) => call<ListResponse>(http.get('/documents', { params: { q: q || undefined, page } })),

  /** IF-04 문서 상세. mode 를 주면 그 방식의 요약 결과 (없거나 생략하면 가장 최근 결과) */
  detail: (id: number, mode?: SummaryMode | null) =>
    call<DocumentDetail>(http.get(`/documents/${id}`,
      { params: { mode: mode ?? undefined }, timeout: POLICY.apiTimeoutMs })),

  /** 요약 결과 삭제. mode 가 없으면 문서 전체. 마지막 결과면 서버가 업로드 파일·원문까지 지운다 */
  remove: (id: number, mode?: SummaryMode | null) =>
    call<DeleteResponse>(http.delete(`/documents/${id}`, { params: { mode: mode ?? undefined } })),

  /** 저장된 원본 파일 (미리보기용) */
  original: async (id: number, name: string): Promise<File> => {
    const blob = await call<Blob>(http.get(`/documents/${id}/file`,
      { responseType: 'blob', timeout: POLICY.apiTimeoutMs }))
    return new File([blob], name, { type: blob.type })
  },

  /** IF-05 요약 파일 다운로드 → 브라우저 저장 */
  download: async (id: number, format: 'txt' | 'pdf', fileName: string, mode?: SummaryMode | null) => {
    const blob = await call<Blob>(http.get(`/documents/${id}/download`, { params: { format, mode: mode ?? undefined }, responseType: 'blob' }))
    const stem = fileName.replace(/\.[^.]+$/, '')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `${stem}_summary.${format}`
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  },

  /** IF-06 유사 문서 검색 */
  similar: (q: string) => call<SimilarResponse>(http.get('/search/similar', { params: { q } })),

  /** 유사 검색 색인 다시 만들기 (v0.26). documentId 가 없으면 색인이 없는 요약된 문서 모두 — 실패한 문서는 failed 로 */
  reindex: (documentId?: number) =>
    call<ReindexResponse>(http.post('/search/reindex', null, { params: { document_id: documentId } }), 'MSG-05'),
}
