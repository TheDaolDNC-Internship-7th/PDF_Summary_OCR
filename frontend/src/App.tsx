// 화면 흐름 (화면 정의서 2장): SCR-01 업로드 → SCR-02 처리 중 → 성공: SCR-03/04 결과 · 실패: 오류 → 다시 시도
//                              SCR-05 문서 목록 → 저장된 결과 열기(다시 요약하지 않음)
import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, toApiError } from './api/client'
import type { ClientConfig, DocumentDetail, JobInfo, SummaryMode } from './api/types'
import { useJobDraft } from './lib/useJobDraft'
import { useJobs, waitForJob, waitForJobLink } from './lib/useJobs'
import { loadAcked, saveAcked } from './lib/acked'
import { findDuplicateJob, findInflightUpload, findWaitingReservation, hasWaitingReservation, sha256Hex } from './lib/fileIdentity'
import { toggleKey } from './lib/selection'
import { testWaitMs } from './lib/timeout'
import { findActiveJob, isFollowableJob, isPillJob, jobsByDoc, jobsSnapshotDiff, waitIndex } from './lib/jobs'
import { JobPill } from './components/JobPill'
import type { ExtractProgress } from './lib/progress'
import { CompactBar } from './components/CompactBar'
import { DocumentList } from './components/DocumentList'
import { listRowKey, type ListRow } from './lib/list'
import { SearchIsland } from './components/SearchIsland'
import { Header, type Tab } from './components/Header'
import { KeywordView } from './components/KeywordView'
import { ModelPanel } from './components/ModelPanel'
import { PdfPreview } from './components/PdfPreview'
import { ErrorState, Processing, type ExtractKind, type Stage } from './components/Processing'
import { Splitter } from './components/Splitter'
import { SummaryView } from './components/SummaryView'
import { UploadCard } from './components/UploadCard'
import { blockId } from './lib/blocks'
import { DEFAULT_EXTS, checkFile, isHwp, isOffice, pdfName } from './lib/files'
import type { SearchMode } from './lib/seg'
import { HWP_UNAVAILABLE, OFFICE_UNAVAILABLE, MSG, MODE_LABEL, deleteConfirm, similarCoverageNote } from './messages'
import { shortTime } from './lib/format'

// 미리보기 칸 폭 (Splitter) — 브라우저에 저장해 새로고침해도 유지
const PREVIEW_DEFAULT = 380
const PREVIEW_MIN = 240
const RESULT_MIN = 420            // 오른쪽 결과 영역 최소 폭
const PREVIEW_KEY = 'pdfbrief.previewWidth'

const PREVIEW_AUTO_RATIO = 0.3    // 직접 조절하지 않았으면 작업 영역 폭의 30% (큰 모니터에서 미리보기도 커짐)

function savedPreviewWidth(): number | null {
  const v = Number(localStorage.getItem(PREVIEW_KEY))
  return Number.isFinite(v) && v >= PREVIEW_MIN ? v : null
}

/** ref 에서 값을 꺼내고 비운다 (할당-읽기 좁히기 회피용 원자적 take) */
function takeRef<T>(r: { current: T | null }): T | null {
  const v = r.current
  r.current = null
  return v
}

/** 서버 확정 시작 시각(ms). 나갔다 들어와도 경과 시간이 리셋되지 않게 WS 값으로 그린다 */
function serverMs(j: { started_at: number | null; created_at: number } | undefined): number | undefined {
  if (!j) return undefined
  const s = (j.started_at ?? j.created_at) * 1000
  return Number.isFinite(s) && s > 0 ? s : undefined
}

type Job =
  | { stage: 'idle'; docId?: number }                                     // docId: 목록에서 연 '요약 전' 문서
  | { stage: 'awaiting'; mode: SummaryMode }                              // 방식 탭의 시작 전 빈 화면 (헤더 토글·파일 칩 유지)
  | { stage: 'loading' }                                                 // 저장 문서 상세 조회 중에는 이전 문서 ID를 보유하지 않음
  | { stage: Stage; docId?: number; jobId?: string; uploadPct: number; startedAt: number; progress?: ExtractProgress }
  | { stage: 'error'; docId?: number; error: ApiError }
  | { stage: 'done'; docId: number }

export default function App() {
  const [tab, setTab] = useState<Tab>('upload')
  const [cfg, setCfg] = useState<ClientConfig | null>(null)
  const [cfgError, setCfgError] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const fileRef = useRef<File | null>(null)   // 선택 파일 미러 (해시 매칭용)
  // 선택 즉시 계산해 두는 내용 해시 (시작 버튼 연타 때 계산 틈으로 중복 등록되는 것 방지 — 시작은 동기 판정)
  const fileHashRef = useRef<{ file: File; hash: string } | null>(null)
  const [previewRequest, setPreviewRequest] = useState<{ status: 'idle' | 'loading' } | { status: 'error'; message: string }>({ status: 'idle' })
  // 방식별 화면 분리: 각 방식이 자기 job·result·탭을 가진다 (공유 화면 없음).
  // 요청 주인은 방식별로 따로 잰다 — 먼저 끝난 쪽이 다른 방식 화면을 덮지 않는다.
  type ModeView = {
    job: Job                    // 이 방식 화면의 상태
    result: DocumentDetail | null   // 이 방식으로 본 저장 결과
    resultTab: 'summary' | 'keywords'
  }
  const idleView = (): ModeView => ({ job: { stage: 'idle' }, result: null, resultTab: 'summary' })
  const [views, setViews] = useState<Record<SummaryMode, ModeView>>({ default: idleView(), sections: idleView() })
  const reqByMode = useRef<Record<SummaryMode, number>>({ default: 0, sections: 0 })
  const claim = (m: SummaryMode): number => ++reqByMode.current[m]
  const owned = (m: SummaryMode, r: number): boolean => reqByMode.current[m] === r
  const claimAll = (): void => { reqByMode.current = { default: reqByMode.current.default + 1, sections: reqByMode.current.sections + 1 } }
  const setView = (m: SummaryMode, patch: Partial<ModeView>): void =>
    setViews((cur) => ({ ...cur, [m]: { ...cur[m], ...patch } }))
  const setViewJob = (m: SummaryMode, job: Job): void =>
    setViews((cur) => ({ ...cur, [m]: { ...cur[m], job } }))
  const updateViewJob = (m: SummaryMode, up: (j: Job) => Job): void =>
    setViews((cur) => ({ ...cur, [m]: { ...cur[m], job: up(cur[m].job) } }))
  // 업로드·추출중인 파일에 대해 "연결되면 이 방식으로 요약 시작" 예약 (같은 파일·다른 방식 시작용).
  // jobId 로 묶어서 엉뚱한 업로드에 발동하지 않게 한다.
  const intentRef = useRef<{ jobId: string; mode: SummaryMode } | null>(null)
  // 방금 올리기 시작한 파일의 해시 (WS 스냅샷 뜨기 전 연타로 같은 파일을 또 올리는 것 방지용)
  const pendingUploadRef = useRef<{ hash: string; since: number } | null>(null)
  // 업로드 HTTP 조차 안 나간 연타분의 이어하기 예약 (연결되면 이 방식으로 시작 — 해시로 매칭)
  const afterUploadRef = useRef<{ hash: string; mode: SummaryMode } | null>(null)
  /** 업로드 추적 3종 정리 (다른 화면 이동·리셋·새 파일 선택 시 — 엉뚱한 이어하기 방지) */
  const clearUploadTrackers = () => {
    intentRef.current = null
    pendingUploadRef.current = null
    afterUploadRef.current = null
  }
  /** 다른 문서 열기: 다른 방식 슬롯에 남은 이전 문서 화면을 비운다 (같은 문서면 유지).
   *  토글 때 낡은 슬롯의 대기 상태가 섞여 보이는 것 방지 — 문서 ID로만 판정한다. */
  const resetOtherSlotIfDifferent = (m: SummaryMode, newDocId: number | null | undefined) => {
    if (newDocId == null) return
    const o: SummaryMode = m === 'default' ? 'sections' : 'default'
    const ov = views[o]
    const oDoc = ('docId' in ov.job ? ov.job.docId : undefined) ?? ov.result?.document_id
    if (oDoc == null || oDoc === newDocId) return
    claim(o)   // 그 슬롯의 늦은 응답·따라가기가 리셋 화면을 덮지 않게
    setView(o, { result: null, job: { stage: 'idle' } })
  }
  const [preview, setPreview] = useState({ pages: 1, needsOcr: false })
  const [converted, setConverted] = useState<File | null>(null)   // HWP 를 변환한 PDF (업로드 후 미리보기용)
  // 미리보기 바이트가 속한 문서 ID. 이름이 같은 다른 문서와 섞지 않게 ID로만 판정한다
  const [previewDocId, setPreviewDocId] = useState<number | null>(null)
  const [summaryMode, setSummaryMode] = useState<SummaryMode>('default')       // 요약 방식: 기본 / 구간별
  const [modeLoading, setModeLoading] = useState(false)                       // 저장된 다른 방식 결과로 바꾸는 중
  // 아래 job/result/resultTab 은 읽기 전용 별칭이다 (쓰기는 setView* 로 방식 슬롯에 — 공유 화면 없음).
  const view = views[summaryMode]
  const job = view.job
  const result = view.result
  const resultTab = view.resultTab
  const [hoveredBlock, setHoveredBlock] = useState<string | null>(null)
  const [blockNavigation, setBlockNavigation] = useState<{ id: string } | null>(null)
  // 알림. jobId 가 있으면 오류 알림 (X를 눌러 읽음 표시하기 전까지 유지). detail 은 실패 사유 자세히.
  const [toastState, setToastState] = useState<{ text: string; jobId: string | null; detail: string | null } | null>(null)
  const toast = toastState?.text ?? null
  const setToast = (text: string | null, jobId: string | null = null, detail: string | null = null) =>
    setToastState(text == null ? null : { text, jobId, detail })
  // 실패 알림 읽음 표시 (유저 저장소 — 새로고침해도 유지, X 누르면 알약에서 빠짐)
  const [acked, setAcked] = useState<Set<string>>(() => loadAcked())
  const ackJob = (id: string) => {
    setAcked((prev) => {
      if (prev.has(id)) return prev
      const next = new Set(prev)
      next.add(id)
      saveAcked(next)
      return next
    })
  }
  const dismissToast = () => {
    if (toastState?.jobId) ackJob(toastState.jobId)
    setToast(null)
  }
  // SCR-05 문서 목록 검색 상태: 검색 아일랜드(헤더)와 목록 표가 공유
  const [listQ, setListQ] = useState('')
  const [listMode, setListMode] = useState<SearchMode>('keyword')
  const [listRows, setListRows] = useState<ListRow[] | null>(null)
  const [listPage, setListPage] = useState(1)
  const [listTotal, setListTotal] = useState(0)
  const [listSize, setListSize] = useState(10)
  const [listLoading, setListLoading] = useState(false)
  const [listError, setListError] = useState<string | null>(null)
  const [listNote, setListNote] = useState<string | null>(null)
  const [deletingKey, setDeletingKey] = useState<string | null>(null)       // 목록에서 삭제 중인 행 key
  const [selected, setSelected] = useState<Set<string>>(new Set())          // 목록에서 선택 삭제할 행 key 집합
  const [bulkDeleting, setBulkDeleting] = useState(false)
  // 목록이 바뀌면(검색·페이지·삭제 후 새로고침) 선택 초기화
  useEffect(() => { setSelected(new Set()) }, [listRows])
  // 요약 작업 실시간 구독 (WCS 대기열·이어보기). WS 끊김 시 run/openSaved 의 폴백 폴링이 이어받는다
  const { jobs: liveJobs, totalActive, connected: jobsConnected } = useJobs()
  const shownTotal = totalActive
  const liveByDoc = jobsByDoc(liveJobs)
  const [reindexingId, setReindexingId] = useState<number | null>(null)     // 목록에서 다시 색인 중인 문서 (v0.26)
  const clearBlockLink = () => { setBlockNavigation(null); setHoveredBlock(null) }

  /** 진행중 작업을 그 방식 화면에 이어붙인다 (목록·알약에서 선택 시). 완료되면 결과 로드 (WS 대기).
   *  칩은 호출자가 정한다 — 따라가기가 바꾸지 않는다. 같은 방식의 늦은 응답만 무효화한다. */
  const followJob = async (j0: JobInfo, keepFile = false) => {
    const m = j0.mode ?? summaryMode
    const docId = j0.document_id
    if (docId == null) return                // 문서 미연결(업로드·추출중)은 followUploading 이 맡는다 (openJob 참고)
    const request = claim(m)
    setTab('upload')
    clearBlockLink()
    setModeLoading(false)
    setFileError(null)
    setView(m, { result: null })   // 결과 탭(요약·키워드)은 보고 있던 대로 유지 — 완료돼도 강제 전환하지 않음
    // 미리보기를 먼저 비운다 (이전 문서 잔상이 남지 않게). 원본은 요약과 병렬로 불러온다
    setPreviewRequest({ status: 'loading' })
    if (!keepFile) setFile(null)             // 같은 화면 토글은 들고 있는 파일을 유지한다
    setConverted(null)
    setPreviewDocId(null)
    // 경과는 로컬 시작이 아니라 서버 확정값으로 — 나갔다 들어와도 초기화되지 않음
    setViewJob(m, { stage: 'summarizing', docId, jobId: j0.job_id, uploadPct: 100, startedAt: serverMs(j0) ?? Date.now() })
    const office = isHwp({ name: j0.file_name }) || isOffice({ name: j0.file_name })
    void api.original(docId, office ? pdfName(j0.file_name) : j0.file_name).then(
      (original) => {
        if (!owned(m, request)) return
        if (office) setConverted(original)
        setFile(original)
        setPreviewDocId(docId)
        setPreviewRequest({ status: 'idle' })
      },
      (e) => {
        if (!owned(m, request)) return
        const error = toApiError(e)
        setPreviewRequest({ status: 'error', message: error.code === 'HTTP_404' || error.code === 'NOT_FOUND'
          ? '원본 파일을 찾을 수 없습니다' : '원본 파일을 불러오지 못했습니다. 잠시 후 다시 열어 주세요.' })
      })
    try {
      const j = j0.status === 'done' || j0.status === 'failed' ? j0 : await waitForJob(j0.job_id, waitMs((timeoutS * 10 + 60) * 1000))
      if (!owned(m, request)) return
      if (j.status === 'failed' || !j.result) {
        const err = j.error
        throw toApiError({ response: { data: { error: err ?? undefined }, status: 502 } }, 'MSG-04')
      }
      const detail = await api.detail(docId, (j.mode ?? m) as SummaryMode)
      if (!owned(m, request)) return
      setView(m, { result: detail })   // 결과 탭은 유지 (키워드 보고 있었으면 키워드에 그대로)
      setViewJob(m, { stage: 'done', docId })
      setToast(MSG['MSG-08'])
      setTimeout(() => setToast(null), 2500)
    } catch (e) {
      if (!owned(m, request)) return
      const error = toApiError(e, 'MSG-04')
      // 보고 있던 작업이 타임아웃이면 서버도 멈춘다 (뒤에서 계속 도는 현상 방지).
      // 이미 다른 화면으로 넘어간 경우는 위에서 return 되므로 건드리지 않는다
      if (error.code === 'TIMEOUT') void api.cancelJob(j0.job_id).catch(() => {})
      setViewJob(m, { stage: 'error', docId, error })
    }
  }
  const [previewW, setPreviewW] = useState(savedPreviewWidth)
  const [maxPreviewW, setMaxPreviewW] = useState(900)
  const [workspaceW, setWorkspaceW] = useState(0)
  const workspace = useRef<HTMLDivElement>(null)

  // 창 크기에 따라 미리보기 최대 폭 = 작업 영역 - 결과 영역 최소 폭
  useEffect(() => {
    const el = workspace.current
    if (!el) return
    const ro = new ResizeObserver(() => {
      setMaxPreviewW(Math.max(PREVIEW_MIN, el.clientWidth - RESULT_MIN - 16))
      setWorkspaceW(el.clientWidth)
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [tab])
  const autoPreviewW = Math.max(PREVIEW_DEFAULT, Math.round(workspaceW * PREVIEW_AUTO_RATIO))
  const changePreviewW = (w: number) => {
    if (w === autoPreviewW) {                          // 더블클릭(기본 폭) → 다시 화면 폭에 맞춰 자동
      setPreviewW(null)
      localStorage.removeItem(PREVIEW_KEY)
      return
    }
    setPreviewW(w)
    localStorage.setItem(PREVIEW_KEY, String(w))
  }
  const shownPreviewW = Math.min(previewW ?? autoPreviewW, maxPreviewW)

  const loadConfig = useCallback(() => {
    api.config().then((c) => { setCfg(c); setCfgError(null) }).catch((e) => setCfgError(toApiError(e).message))
  }, [])
  useEffect(loadConfig, [loadConfig])

  // SCR-05 문서 목록 검색: 목록 탭에 처음 들어가면 최신순 10건
  const searchList = useCallback(async (m: SearchMode, query: string, p: number) => {
    setListLoading(true); setListError(null); setListNote(null)
    try {
      if (m === 'keyword') {
        const r = await api.list(query.trim(), p)
        setListRows(r.items); setListTotal(r.total); setListSize(r.page_size); setListPage(r.page)
      } else {
        const r = await api.similar(query.trim())
        setListRows(r.items); setListTotal(r.items.length); setListPage(1)
        // 요약된 문서 중 색인에서 빠진 게 있으면 알린다 (v0.26 — 예전엔 0건일 때만 안내해 일부 누락을 알 수 없었음)
        const coverage = similarCoverageNote(r.summarized_documents ?? 0, r.indexed_documents, r.failed_documents ?? 0)
        if (coverage) setListNote(coverage)
        else if (!r.indexed_documents) setListNote('아직 유사 검색용 색인이 만들어진 문서가 없습니다. (요약을 마친 문서가 색인됩니다)')
      }
    } catch (e) {
      setListError(toApiError(e).message); setListRows([])
    } finally {
      setListLoading(false)
    }
  }, [])
  useEffect(() => {
    if (tab === 'list' && listRows === null && !listLoading) void searchList('keyword', '', 1)
  }, [tab, listRows, listLoading, searchList])
  const listPages = Math.max(1, Math.ceil(listTotal / listSize))

  // 처리 중에도 다른 파일을 올리면 서버 대기열에 등록된다 (한 번에 한 파일씩 순차 처리)
  const isBusyStage = (s: Job['stage']): boolean =>
    s === 'uploading' || s === 'extracting' || s === 'summarizing' || s === 'awaiting'
  const busy = isBusyStage(views.default.job.stage) || isBusyStage(views.sections.job.stage)   // 어느 방식이 돌든 헤더·작업영역 유지
  // 테스트용 대기 단축 (localStorage pdfbrief.waitS 초). null 이면 아래 정상식 사용
  const tmoFix = testWaitMs()
  // 대기 타임아웃은 서버 기한(job_timeout_s)을 따른다. +60초는 WS·폴링 뭉치 여유.
  // 프론트는 기한을 정하지 않고 서버 결과를 기다리기만 한다 (구 서버는 예전 추측식).
  const waitMs = (legacyMs: number): number =>
    tmoFix ?? (cfg?.job_timeout_s != null ? (cfg.job_timeout_s + 60) * 1000 : legacyMs)
  const allowed = cfg?.allowed_exts ?? DEFAULT_EXTS
  const maxMb = cfg?.max_upload_mb ?? 20
  const timeoutS = cfg?.ai_timeout_s ?? 600

  const chooseFile = (f: File) => {
    // 고르는 즉시 형식·크기 검사 (MSG-01/02). HWP 는 서버에 변환기가 없으면 미리 막는다
    const err = checkFile(f, allowed, maxMb)
      ?? (isHwp(f) && cfg?.hwp?.available === false ? HWP_UNAVAILABLE : null)
      ?? (isOffice(f) && cfg?.office?.available === false ? OFFICE_UNAVAILABLE : null)
    clearBlockLink()
    claimAll()   // 새 파일: 모든 방식 화면의 늦은 응답을 무효화
    clearUploadTrackers()   // 다른 파일을 고르면 이전 이어하기 예약은 버린다
    setModeLoading(false)
    setPreviewRequest({ status: 'idle' })
    setFileError(err)
    setFile(err ? null : f)
    fileRef.current = err ? null : f
    fileHashRef.current = null
    if (!err && f) {
      const ff = f
      void sha256Hex(ff).then((h) => {
        if (fileRef.current === ff) fileHashRef.current = { file: ff, hash: h }
      }).catch(() => { /* 해시 실패 시 시작할 때 계산 */ })
    }
    setConverted(null)
    setPreviewDocId(null)   // 고른 파일은 아직 문서가 아님 — 이름 기준 매칭 금지
    setViews({ default: idleView(), sections: idleView() })
  }

  /** Office/HWP 문서는 변환 PDF 를 미리보기로 둔다.
   *  요약이 어떤 경로로 완료돼도 (시작/따라가기/이어보기/방식 전환) 보장한다. */
  const ensureConverted = (doc: { document_id: number; file_name: string; file_type: string }) => {
    if (doc.file_type !== 'hwp' && doc.file_type !== 'office') return
    void api.original(doc.document_id, pdfName(doc.file_name)).then(
      // 변환본·문서 ID는 한 쌍으로만 갱신 (이름이 같은 다른 문서와 섞지 않게)
      (original) => { setConverted((c) => c ?? original); setPreviewDocId((cur) => cur ?? doc.document_id) },
      () => undefined,   // 실패해도 결과는 보임 (기존 동작 유지)
    )
  }

  /** 요약 등록→완료 대기→결과 로드 (문서 확정 후 공용 흐름).
   *  그 방식 슬롯에만 쓴다 — 다른 방식 화면을 건드리지 않는다 (막지 않고 나란히 진행).
   *  칩은 호출자가 정한다 — 시작이 바꾸지 않는다. 끝난 쪽은 그 방식 화면에, 보는 중이 아니면 토스트로 알린다. */
  const runSummary = async (id: number, mode: SummaryMode) => {
    const startedAt = Date.now()
    const request = claim(mode)
    clearBlockLink()
    let summaryJobId: string | null = null   // 타임아웃 시 서버 취소용
    try {
      // 작업 큐에 등록 후 완료까지 대기 (WS 실시간). 동시 요청은 서버에서 순차 처리.
      const created = await api.createJob({ documentId: id, mode })
      summaryJobId = created.job_id
      // 같은 문서·방식의 낡은 실패 알림은 새 등록이 대체한다 (읽음 표시)
      for (const f of liveJobs) {
        if (f.status === 'failed' && f.document_id === id && f.mode === mode) ackJob(f.job_id)
      }
      if (!owned(mode, request)) return
      setViewJob(mode, { stage: 'summarizing', docId: id, jobId: created.job_id, uploadPct: 100, startedAt: serverMs(created) ?? startedAt })
      const finished = await waitForJob(created.job_id, waitMs((timeoutS * (mode === 'sections' ? 10 : 3) + 60) * 1000))
      if (!owned(mode, request)) return
      if (finished.status === 'failed' || !finished.result) {
        throw toApiError({ response: { data: { error: finished.error ?? undefined }, status: 502 } }, 'MSG-04')
      }
      const detail = await api.detail(id, mode)
      if (!owned(mode, request)) return
      setView(mode, { result: detail })   // 결과 탭은 유지
      setViewJob(mode, { stage: 'done', docId: id })
      ensureConverted(detail)
      setToast(MSG['MSG-08'])
      setTimeout(() => setToast(null), 2500)
    } catch (e) {
      if (!owned(mode, request)) return
      const error = toApiError(e, 'MSG-04')
      if (error.code === 'TIMEOUT' && summaryJobId) void api.cancelJob(summaryJobId).catch(() => {})
      setViewJob(mode, { stage: 'error', docId: id, error })
    }
  }

  /** 시작하기 / 다시 시도. summaryOnly: 업로드가 이미 끝났으면 IF-02 만 다시 */
  /** 시작하기 / 다시 시도. summaryOnly: 업로드가 이미 끝났으면 IF-02 만 다시 */
  const run = async (summaryOnly: boolean) => {
    if (job.stage === 'loading') return
    const m = summaryMode   // 시작 시점 방식에 고정 — 진행 중 토글이 바꿔도 이 실행은 이 방식 슬롯에 그린다
    let docId = summaryOnly ? ('docId' in job ? job.docId : undefined) : undefined
    // 같은 내용의 파일이 이미 서버에서 돌고 있으면:
    // - 같은 방식이면 그쪽에 붙고, 다른 방식이면 그 방식으로도 대기열에 등록한다 (해시 = 파일의 ID, 이름 무관)
    let fileHash: string | null = null
    if (!summaryOnly && file) {
      // 선택할 때 미리 계산해 둔 해시를 우선 사용 — 시작 순간의 동기 판정으로 연타 중복 등록을 막는다
      if (fileHashRef.current?.file === file) {
        fileHash = fileHashRef.current.hash
      } else {
        try {
          fileHash = await sha256Hex(file)
        } catch {
          fileHash = null   // 해시 실패 시 중복 검사를 건너뛰고 그대로 진행
        }
      }
      if (fileHash && pendingUploadRef.current?.hash === fileHash) {
        // 서버에 진행 흔적이 없는데 오래됐으면 죽은 예약으로 보고 정리한다 (좀비 방지 —
        // 스냅샷에 안 잡히는 실패·소멸 업로드에 갇히지 않게. 8초는 폴링 주기의 여유).
        // 정리되면 아래에서 새로 판단해 필요하면 다시 올린다.
        const pendAgeS = (Date.now() - (pendingUploadRef.current?.since ?? 0)) / 1000
        if (!findDuplicateJob(liveJobs, fileHash) && pendAgeS > 8) {
          pendingUploadRef.current = null
          if (afterUploadRef.current?.hash === fileHash) afterUploadRef.current = null
        }
      }
      if (fileHash && pendingUploadRef.current?.hash === fileHash) {
        // 같은 파일 업로드 HTTP 조차 아직 안 끝남 (연타·WS 시차) → 중복 올리지 않고 연결되면 이어서 시작
        afterUploadRef.current = { hash: fileHash, mode: m }
        // 이 화면은 이제 그 방식의 예약을 따라간다 (추출 화면에 머물지 않음 — 늦은 전환 방지).
        // request 는 올리지 않는다 — 먼저 올린 실행의 연결 때 이어받기가 살아 있어야 해서.
        const followReservation = (jid: string) => {
          setViewJob(m, { stage: 'summarizing', jobId: jid, uploadPct: 100, startedAt: Date.now() })
        }
        const reserved = findWaitingReservation(liveJobs, fileHash, m)
        if (reserved) {
          // 같은 예약이 이미 대기열에 있음 (연타) → 새로 만들지 않고 바로 따라간다
          followReservation(reserved.job_id)
          setToast(`'${file.name}' ${MODE_LABEL[m]} 요약도 대기열에 넣었습니다`)
          setTimeout(() => setToast(null), 2500)
          return
        }
        // 스냅샷에 잡히면 pre-link 로 바로 대기열에 올린다 (문서 연결을 기다리지 않음 — 늦은 등록 방지).
        // 실패해도 아래 예약이 연결 때 이어받고, 연결 때는 서버가 예약을 재사용하므로 중복 등록되지 않는다.
        // 단, 접수 모드와 같은 방식은 업로드 본편이 그 요약이 되므로 예약하지 않는다 (중복 실행 방지).
        const inflight = findInflightUpload(liveJobs, fileHash)
        if (inflight && inflight.mode !== m) {
          api.createJob({ uploadJobId: inflight.job_id, mode: m }).then(
            (created) => {
              if (pendingUploadRef.current?.hash !== fileHash) return   // 그 사이 다른 실행이 주인이 됨
              followReservation(created.job_id)
            },
            () => { /* 실패해도 아래 예약이 연결 때 이어받는다 */ },
          )
        }
        setToast(`업로드가 끝나면 ${MODE_LABEL[m]} 요약을 시작합니다`)
        setTimeout(() => setToast(null), 2500)
        return
      }
      if (fileHash) {
        const dupe = findDuplicateJob(liveJobs, fileHash)
        if (dupe && dupe.mode === m) {
          setToast(MSG['MSG-09'])
          setTimeout(() => setToast(null), 2500)
          openJob(dupe)
          return
        }
        if (dupe && dupe.document_id != null) {
          // 다른 방식 진행중 + 문서 확정됨 → 그 방식으로도 대기열에 등록 (막지 않음)
          setToast(`'${file.name}' ${MODE_LABEL[m]} 요약도 대기열에 넣었습니다`)
          setTimeout(() => setToast(null), 2500)
          return runSummary(dupe.document_id, m)
        }
        if (dupe) {
          // 문서 미확정(업로드·추출중) → 먼저 대기열에 올려두고 따라가면서 연결되면 이어서 시작
          if (hasWaitingReservation(liveJobs, fileHash, m)) {
            // 같은 예약이 이미 대기열에 있음 (연타) → 새로 만들지 않고 연결 때 이어받는다
          } else try {
            await api.createJob({ uploadJobId: dupe.job_id, mode: m })
          } catch {
            /* 구서버 등 실패 시 기존 intent 경로로 폴백 */
          }
          intentRef.current = { jobId: dupe.job_id, mode: m }
          setToast(`업로드가 끝나면 ${MODE_LABEL[m]} 요약을 시작합니다`)
          setTimeout(() => setToast(null), 2500)
          openJob(dupe)
          return
        }
      }
    }
    const request = claim(m)   // 이후 실행은 여기서 주인이 바뀐다. 위 조기반환들은 화면을 건드리지 않음
    intentRef.current = null   // 새 시작이 이전 이어하기 예약을 덮는다 (연타분은 afterUpload 로 따로 둠)
    if (summaryOnly && docId != null) {
      const live = findActiveJob(liveJobs, docId, m)
      if (live) {
        setToast(MSG['MSG-09'])
        setTimeout(() => setToast(null), 2500)
        void followJob(live, true)
        return
      }
      return runSummary(docId, m)
    }
    const startedAt = Date.now()
    clearBlockLink()                                       // 같은 문서를 다시 요약해도 예전 블록 강조·이동이 남지 않게
    try {
      if (docId === undefined) {
        if (!file) return
        const srcFile = file   // 화면 파일이 바뀌어도 이 실행은 처음 고른 파일로 간다
        if (fileHash) pendingUploadRef.current = { hash: fileHash, since: Date.now() }   // 연타 중복 업로드 방지용
        if (afterUploadRef.current?.hash !== fileHash) afterUploadRef.current = null   // 새 업로드가 시작되면 이전 이어하기는 무효
        setConverted(null)          // 새 업로드: 이전 문서의 변환 미리보기는 무효 (이름이 같아도 섞지 않게)
        setPreviewDocId(null)
        setViewJob(m, { stage: 'uploading', jobId: undefined, uploadPct: 0, startedAt })
        // 202 즉시 반환 — 추출·요약은 서버 워커가 순차 처리. 연결되면 문서 번호가 나온다
        const up = await api.upload(srcFile, {
          timeoutMs: tmoFix ?? 120000,   // HTTP 전송만 기다린다 (추출 대기는 아래 waitForJobLink 가 서버 기한으로)
          mode: m,   // 접수 때 확정 — 단일 작업 레코드로 업로드~요약까지 연결되므로 추출 완료 후 이 방식으로 바로 요약한다
          // 이 실행이 아직 화면 주인일 때만 진행을 그린다 — 처리 중에 다른 파일을 올리면(대기열) 예전 업로드의
          // 진행(예: 쪽 8/10)이 새 파일 화면에 섞여 들어가던 것 방지
          onProgress: (pct) => { if (owned(m, request)) updateViewJob(m, (j) => (j.stage === 'uploading' ? { ...j, uploadPct: pct } : j)) },
          onUploaded: () => { if (owned(m, request)) updateViewJob(m, (j) => (j.stage === 'uploading' ? { ...j, stage: 'extracting' } : j)) },
        })
        if (!owned(m, request)) return
        setViewJob(m, { stage: 'uploading', jobId: up.job_id, uploadPct: 100, startedAt })
        updateViewJob(m, (j) => (j.stage === 'uploading' ? { ...j, stage: 'extracting' } : j))
        const linked = await waitForJobLink(up.job_id, waitMs((timeoutS * 10 + 60) * 1000), (cur) => {
          if (!owned(m, request) || !cur.progress) return
          const p = cur.progress
          updateViewJob(m, (jj) => (jj.stage === 'extracting'
            ? { ...jj, jobId: up.job_id, progress: { page: p.page ?? 0, pages: p.pages ?? 0, step: p.step ?? 'extracting' } } : jj))
        })
        if (!owned(m, request)) return
        if (linked.document_id == null) return
        docId = linked.document_id
        setPreviewDocId(docId)   // 지금 화면 파일(로컬 선택본)이 이 문서의 바이트임 — ID로 확정
        pendingUploadRef.current = null
        // 연타로 들어온 이어하기 예약이 이 업로드 것이면 연결되자마자 그 방식으로 시작 (나란히 진행)
        const au = takeRef(afterUploadRef)
        if (au && au.hash === fileHash) {
          return runSummary(docId, au.mode)
        }
        // 연결된 순간부터는 서버 확정 시각으로 경과를 잰다
        updateViewJob(m, (j) => (j.stage === 'extracting' && j.docId === undefined
          ? { ...j, jobId: up.job_id, startedAt: serverMs(linked) ?? j.startedAt } : j))
        if (isHwp(srcFile) || isOffice(srcFile)) {           // 변환 PDF 로 미리보기 교체 (실패해도 요약은 계속)
          const reqSnap = request
          api.original(docId, pdfName(srcFile.name)).then(
            (original) => {
              // 늦게 도착한 예전 문서의 변환본이 지금 화면을 덮지 않게 (다른 파일 열기·새 실행은 request 를 올린다)
              if (!owned(m, reqSnap)) return
              setConverted(original)
            },
            () => undefined)
        }
      }
      const id = docId
      if (id === undefined) return   // 파일 없이 올 수 없음 (canSubmit 이 막음)
      // 서버가 접수 모드로 이미 자동 등록했으므로 그 방식(시작 시점)으로 따라붙는다.
      // 다른 방식을 원하면 그 방식에서 시작하기를 누른다 (토글이 등록을 대신하지 않음).
      return runSummary(id, m)
    } catch (e) {
      if (!owned(m, request)) return
      const error = toApiError(e, docId === undefined ? 'MSG-03' : 'MSG-04')
      pendingUploadRef.current = null   // 실패하면 이어질 업로드가 없음
      afterUploadRef.current = null
      setViewJob(m, { stage: 'error', docId, error })
    }
  }

  /** 제목 클릭 → 홈(요약하기 첫 화면). 처리 중이어도 첫 화면으로 — 진행 중인 작업은 서버 대기열에서 계속되고
   *  헤더 알약·완료 알림으로 보인다 (화면만 떠남: run 은 request 가 바뀌어 이후 화면을 건드리지 않음) */
  const goHome = () => {
    setTab('upload')
    reset()
  }

  const reset = () => {
    claimAll()
    clearUploadTrackers()
    setModeLoading(false)
    setPreviewRequest({ status: 'idle' })
    clearBlockLink()
    setFile(null); setConverted(null); setFileError(null); setPreviewDocId(null)
    setViews({ default: idleView(), sections: idleView() })
  }

  /** 문서 목록에서 열기: 진행중 작업이면 그 UI를 이어보고, 아니면 저장된 결과를 불러온다. */
  const openSaved = async (id: number, name: string, mode?: SummaryMode | null) => {
    // (예전엔 '같은 이름의 파일을 올리는 중' 이면 저장된 결과 대신 진행 화면을 보였다 — 이름만 같은 예전 문서도 납치돼서 제거.
    //  올리는 중인 새 문서는 아직 문서 번호가 없어 목록에서는 작업 행(onOpenJob)으로만 열린다)
    // 소켓에 잡힌 진행중 작업이 있으면 즉시 이어보기. 저장된 결과 행(mode 있음)을 눌렀는데
    // 그 방식의 진행중 작업이 없으면 저장된 결과를 보여준다 (다른 방식 진행중으로 납치 금지)
    clearUploadTrackers()   // 저장된 문서로 이동 — 진행중 업로드 추적·이어하기는 끝
    claimAll()              // 다른 문서로 이동 — 모든 방식 화면의 늦은 응답을 무효화
    const m = mode ?? summaryMode
    if (mode) setSummaryMode(mode)
    resetOtherSlotIfDifferent(m, id)   // 다른 문서면 다른 슬롯 잔재도 리셋 (ID 기준)
    const live = findActiveJob(liveJobs, id, mode)
    if (live && (mode == null || live.mode === mode)) {
      setSummaryMode(live.mode ?? m)
      void followJob(live, true)
      return
    }
    let slot = m
    let guard = claim(m)   // 화면 슬롯이 바뀌면 주인 토큰도 함께 옮긴다
    setModeLoading(false)
    // 소켓에 아직 안 뜬 경합 대비: 서버에 한 번 확인
    try {
      const active = await api.activeJob(id)
      if (active && owned(slot, guard)) {
        setSummaryMode(active.mode ?? m)
        void followJob(active, true)
        return
      }
    } catch { /* 조회 실패는 저장 결과 경로로 계속 */ }
    setView(m, { job: { stage: 'loading' }, result: null })   // 결과 탭은 유지
    setFile(null)
    setConverted(null)
    setPreviewDocId(null)
    setPreviewRequest({ status: 'loading' })
    setTab('upload')
    clearBlockLink()
    setFileError(null)
    try {
      const detail = await api.detail(id, mode)
      if (!owned(slot, guard)) return
      const actual = detail.summary?.mode ?? m
      if (actual !== m) {   // 요청 방식에 결과가 없어 가장 최근 것을 돌려줌 — 그 방식 화면에 둔다
        setSummaryMode(actual)
        setView(m, { job: { stage: 'idle' }, result: null })   // 결과 탭은 유지
      }
      slot = actual
      guard = claim(actual)   // 화면 슬롯이 바뀌면 주인도 그 슬롯으로
      setView(actual, {
        result: detail.summary ? detail : null,   // 결과 탭은 유지 (강제로 요약 탭에 끌고 가지 않음)
        job: detail.summary ? { stage: 'done', docId: id } : { stage: 'idle', docId: id },
      })
      // 원본 미리보기 (HWP·Office 는 백엔드가 변환 PDF 를 준다). 실패해도 결과는 보임
      setConverted(null)
      const office = isHwp({ name }) || isOffice({ name })
      try {
        const original = await api.original(id, office ? pdfName(name) : name)
        if (!owned(slot, guard)) return
        if (office) setConverted(original)
        setFile(original)
        setPreviewDocId(detail.document_id ?? id)   // 이름이 아닌 문서 ID로 귀속
        setPreviewRequest({ status: 'idle' })
      } catch (e) {
        if (!owned(slot, guard)) return
        const error = toApiError(e)
        setPreviewRequest({ status: 'error', message: error.code === 'HTTP_404' || error.code === 'NOT_FOUND'
          ? '원본 파일을 찾을 수 없습니다' : '원본 파일을 불러오지 못했습니다. 잠시 후 다시 열어 주세요.' })
      }
    } catch (e) {
      if (!owned(slot, guard)) return
      setPreviewRequest({ status: 'idle' })
      setViewJob(slot, { stage: 'error', error: toApiError(e) })
    }
  }

  /** 요약 방식 선택. 방식별 화면 분리 — 전환하면 그 방식의 화면으로 간다:
   *  진행중 작업 → 추출중 → 저장된 결과 → 시작 전 빈 화면 순. 등록은 시작 버튼이 한다 (토글만으로 만들지 않음) */
  /** 요약 방식 선택: 그 방식 화면으로 간다 (탭 분리).
   *  진행중 보기 → 추출중 보기 → 저장된 결과 → 시작 전 빈 화면 순. 등록은 시작 버튼 몫 (토글이 만들지 않음).
   *  쓰는 슬롯은 그 방식 하나뿐 — 다른 방식 화면을 건드리지 않는다. */
  const chooseSummaryMode = async (m: SummaryMode) => {
    setSummaryMode(m)
    const v = views[m]
    // 토글은 슬롯 저장분을 그대로 보여주지 않는다 — 아래에서 문서 ID로 서버에 새로 확인한다
    const curId = 'jobId' in v.job && v.job.jobId ? v.job.jobId : undefined
    // 2. 문서 찾기: 그 방식 화면의 docId → 따라가던 작업의 스냅샷 → 저장 결과 → 다른 방식 화면의 문서
    const vDocId = 'docId' in v.job ? v.job.docId : undefined
    const followedDocId = curId ? liveJobs.find((x) => x.job_id === curId)?.document_id : undefined
    const other = m === 'default' ? views.sections : views.default
    const otherDocId = ('docId' in other.job ? other.job.docId : undefined) ?? other.result?.document_id
    const docId = vDocId ?? followedDocId ?? v.result?.document_id ?? otherDocId
      if (docId == null) {
        // 문서 확정 전(업로드·추출중): 이동은 보기만 한다. 등록은 시작 버튼 몫 — 토글이 대기열을 만들지 않는다.
        // 진행·불러오기·오류 화면은 건드리지 않는다.
        if (v.job.stage === 'error' || v.job.stage === 'loading') return
        // 시작 예약한 방식이면 그 예약을 찾아서 따라간다 (못 찾으면 스냅샷 전 — 화면 유지).
        const au = afterUploadRef.current
        if (au && m === au.mode) {
          const r = findWaitingReservation(liveJobs, au.hash, m)
          if (r && r.job_id !== curId) {
            setViewJob(m, { stage: 'summarizing', jobId: r.job_id, uploadPct: 100, startedAt: Date.now() })
          }
          return
        }
        if (au) return   // 다른 방식 예약 진행중 — 화면 유지 (추출 끝나면 이어받기가 정리)
        // 올리는 중인 파일이면 추출 화면 유지 (지우면 시작화면으로 꺼지고 시작 버튼도 없어진다).
        if (pendingUploadRef.current != null) return
        // 예약 없음: 같은 파일 진행중이 있으면 보기만 따라간다 (등록 금지).
        if (file) {
          let h: string | null = null
          try { h = await sha256Hex(file) } catch { h = null }
          const target = h ? liveJobs.find((x) => x.content_hash === h && x.mode === m
            && x.document_id == null && isPillJob(x)) : undefined
          if (target) { void followUploading(target); return }
        }
        // 진짜로 아무것도 없음 → 그 방식의 시작 안내 빈 화면으로 (탭 분리감).
        // 이탈 표시(주인 교체)를 해야 나중에 끝나도 여기로 끌려오지 않고 토스트만 뜬다.
        claim(m)
        clearBlockLink()
        setView(m, { result: null, job: { stage: 'awaiting', mode: m } })   // 결과 탭은 유지
        return
      }
      // 3. 서버 기준으로 진행중 확인 (슬롯 저장분 신뢰 금지 — 문서 ID로 새로 조회)
      const request = claim(m)
      setModeLoading(true)
      const serverActive = await api.activeJob(docId).catch(() => null)
      if (!owned(m, request)) return
      // 서버 활성 우선, 스냅샷은 경합 보완 (둘 다 문서 ID·방식 일치분만 — 남의 방식 끌고 오기 금지)
      const live = (serverActive && serverActive.mode === m
          && (serverActive.status === 'extracting' || serverActive.status === 'queued' || serverActive.status === 'running'))
        ? serverActive
        : findActiveJob(liveJobs, docId, m)
      if (live) {
        if (curId !== live.job_id) void followJob(live, true)
        else if (owned(m, request)) setModeLoading(false)   // 이미 그 작업을 보고 있음
        return
      }
      const extracting = liveJobs.find((x) => x.document_id === docId && x.mode === m
        && (x.status === 'uploading' || x.status === 'extracting'))
      if (extracting) { void followJob(extracting, true); return }
      // 4. 저장된 결과가 있으면 새로 보여준다 (캐시 표시 금지 — 항상 조회)
      try {
        const detail = await api.detail(docId, m)
        if (!owned(m, request)) return
        // 저장된 결과가 그 방식일 때만 보여준다 (detail 은 없으면 가장 최근 결과를 돌려주므로 모드 확인 필수)
        if (detail.summary?.mode === m) {
          clearBlockLink()
          ensureConverted(detail)
          setView(m, { result: detail, job: { stage: 'done', docId } })   // 결과 탭은 유지
          return
        }
      } catch {
        /* 저장 결과 조회 실패 — 시작 전 빈 화면으로 */
      } finally {
        if (owned(m, request)) setModeLoading(false)
      }
      if (!owned(m, request)) return
      // 그 방식은 시작 전 → 시작하기 빈 화면 (START 누르면 등록·따라감)
      clearBlockLink()
      setView(m, { result: null, job: { stage: 'idle', docId } })   // 결과 탭은 유지
  }

  /** 목록에서 결과를 지웠을 때: 그 문서가 열린 방식 슬롯만 정리한다 (다른 방식 화면은 건드리지 않음) */
  const onDeleted = (id: number, mode: SummaryMode | null, documentDeleted: boolean) => {
    claimAll()   // 지운 문서의 늦은 응답은 무효
    clearUploadTrackers()
    // 지운 문서의 미리보기 귀속도 해제 — 이름이 같은 다른 문서에 덧씌워지지 않게
    setPreviewDocId((cur) => (cur === id ? null : cur))
    ;(['default', 'sections'] as SummaryMode[]).forEach((mm) => {
      const w = views[mm]
      const wdoc = w.result?.document_id ?? ('docId' in w.job ? w.job.docId : undefined)
      if (wdoc !== id) return
      if (documentDeleted || !mode) {
        setView(mm, { result: null, resultTab: 'summary', job: { stage: 'idle' } })
        return
      }
      if (w.result && w.result.summary?.mode === mode) {
        // 지운 방식 화면은 시작 전 상태로 (같은 문서 다른 방식 결과는 목록에서 다시 열 수 있음)
        setView(mm, { result: null, resultTab: 'summary', job: { stage: 'idle', docId: id } })
      } else if (w.result) {
        setView(mm, { result: { ...w.result, modes: (w.result.modes ?? []).filter((x) => x !== mode) } })
      }
    })
  }

  /** 목록에서 결과 삭제 (v0.22): 마지막 결과면 업로드 파일까지 */
  const removeListRow = async (r: ListRow) => {
    const mode = r.mode ?? null
    if (!window.confirm(deleteConfirm(r.file_name, mode, shortTime(r.created_at), r.doc_modes ?? []))) return
    const key = listRowKey(r)
    setDeletingKey(key); setListError(null)
    try {
      const res = await api.remove(r.document_id, mode)
      onDeleted(r.document_id, mode, res.document_deleted)
      // 지금 쪽이 비면 앞 쪽으로 (행 1개 남은 상태에서 지운 경우)
      const lastOnPage = (listRows?.length ?? 0) <= 1 && listPage > 1
      await searchList('keyword', listQ, lastOnPage ? listPage - 1 : listPage)
      setListNote(res.document_deleted ? `'${r.file_name}' 을(를) 삭제했습니다 (업로드 파일 포함).`
        : `'${r.file_name}' 의 ${MODE_LABEL[mode!]} 요약 결과를 삭제했습니다.`)
    } catch (e) {
      setListError(toApiError(e).message)
    } finally {
      setDeletingKey(null)
    }
  }

  /** 목록에서 선택 삭제: 행 = 문서×방식, 모드가 없으면 문서 전체. 실패한 건 남기고 결과를 안내 */
  const removeSelected = async (rows: ListRow[]) => {
    if (rows.length === 0 || bulkDeleting) return
    const preview = rows.map((r) => r.file_name)
    if (!window.confirm(`선택한 ${rows.length}건을 삭제할까요?\n${preview.slice(0, 5).join('\n')}`
      + `${rows.length > 5 ? `\n…외 ${rows.length - 5}건` : ''}\n마지막 결과는 업로드 파일까지 지워집니다.`)) return
    setBulkDeleting(true); setListError(null)
    let ok = 0
    const failed: string[] = []
    for (const r of rows) {
      try {
        const res = await api.remove(r.document_id, r.mode ?? null)
        onDeleted(r.document_id, r.mode ?? null, res.document_deleted)
        ok += 1
      } catch {
        failed.push(r.file_name)
      }
    }
    setBulkDeleting(false)
    // 지금 쪽이 비면 앞 쪽으로 (removeListRow 와 같은 규칙)
    const remaining = (listRows?.length ?? 0) - ok
    if (remaining <= 0 && listPage > 1) await searchList(listMode, listQ, listPage - 1)
    else await searchList(listMode, listQ, listPage)
    if (failed.length === 0) setListNote(`선택한 ${ok}건을 삭제했습니다.`)
    else {
      setListNote(`선택한 ${ok}건을 삭제했습니다.`)
      setListError(`${failed.length}건 실패: ${failed.slice(0, 3).join(', ')}${failed.length > 3 ? '…' : ''}`)
    }
  }

  /** 목록에서 다시 색인 (v0.26): 실패하면 이유를 안내 */
  const reindexListRow = async (r: ListRow) => {
    setReindexingId(r.document_id); setListError(null)
    try {
      const res = await api.reindex(r.document_id)
      await searchList('keyword', listQ, listPage)
      setListNote(res.failed.length ? `'${r.file_name}' 다시 색인 실패: ${res.failed[0].error}`
        : `'${r.file_name}' 을(를) 다시 색인했습니다. 이제 유사 문서 검색에 나옵니다.`)
    } catch (e) {
      setListError(toApiError(e).message)
    } finally {
      setReindexingId(null)
    }
  }

  const previewFile = converted ?? file
  // PDF 는 미리보기에서 쪽수를 알 수 있으므로 상한을 넘으면 올리기 전에 알린다 (HWP 는 변환 후 서버가 알림)
  const maxPages = cfg?.max_pages ?? 300
  const pageLimitError = file && !converted && preview.pages > maxPages
    ? `문서가 너무 깁니다 (${preview.pages}쪽). ${maxPages}쪽 이하 문서만 처리할 수 있습니다.` : null
  const shownFileError = fileError ?? pageLimitError
  const extractKind: ExtractKind = file && isHwp(file) ? 'hwp' : file && isOffice(file) ? 'office' : preview.needsOcr ? 'ocr' : 'text'

  // 결과가 나온 뒤에도 요약 방식을 바꾸면 같은 문서를 그 방식으로 다시 요약할 수 있다 (업로드 없이 IF-02 만)
  const doneMode = result?.summary?.mode ?? 'default'
  const modeChanged = job.stage === 'done' && summaryMode !== doneMode
  const linkedDoc = job.stage === 'done' ? result : null
  const savedLoading = job.stage === 'loading'
  const docId = 'docId' in job ? job.docId : undefined
  // 처리 중에도 추가 등록 가능 (서버 FIFO 대기열). busy 는 버튼 잠금이 아니라 안내 문구에만 쓴다
  const canSubmit = !modeLoading && !savedLoading && (!!file || docId !== undefined) && !shownFileError && (job.stage !== 'done' || modeChanged)
  // 진입점 정리: 시작 전(파일만 고른 상태 포함)에는 미리보기·결과 칸을 숨긴다.
  // 처리 중·불러오기·오류·저장 문서·결과가 있을 때만 보여준다.
  const showWorkspace = !!result || busy || job.stage === 'loading' || job.stage === 'error'
    || (job.stage === 'idle' && job.docId !== undefined)   // awaiting 는 busy 에 포함됨
  // 내가 보지 않는 사이 끝난 작업: 토스트로 알린다 (목록 새로고침은 아래 스냅샷 감시기가 담당)
  const [mountTime] = useState(() => Date.now() / 1000)
  const seenFinished = useRef<Set<string>>(new Set())
  useEffect(() => {
    for (const j of liveJobs) {
      if ((j.status === 'done' || j.status === 'failed') && !seenFinished.current.has(j.job_id)) {
        seenFinished.current.add(j.job_id)
        if (seenFinished.current.size > 200) seenFinished.current.clear()
        if ((j.created_at ?? 0) < mountTime - 5) continue   // 이전 세션(새로고침 전) 작업은 알리지 않음
        // 보는 중인 작업이 끝났으면 화면이 받는다 (토스트 생략). 화면 밖(다른 방식 포함)은 토스트로 알림.
        const cvJobId = 'jobId' in job && job.jobId ? job.jobId : undefined
        const viewing = (cvJobId != null && cvJobId === j.job_id)
          || (job.stage === 'done' && result?.document_id === j.document_id
            && (j.mode == null || result?.summary?.mode === j.mode))
          || (job.stage === 'error' && 'docId' in job && job.docId === j.document_id)
        if (viewing) continue
        if (j.status === 'done') {
          setToast(`'${j.file_name}' 요약이 끝났습니다`)
          setTimeout(() => setToast(null), 2500)
        } else {
          // 실패는 자동으로 지우지 않음 — X를 눌러 읽음 표시하기 전까지 알약에 남김
          setToast(j.error?.message || MSG['MSG-04'], j.job_id, j.error?.detail || null)
        }
      }
    }
  }, [liveJobs, job, result, tab, mountTime])
  // 문서 목록 자동 새로고침: 새 작업·상태 변경·문서 연결이 보이면 목록을 다시 읽는다 (쿨다운 5초, 목록 탭에서만)
  const jobsSig = useRef(new Map<string, string>())
  const snapInit = useRef(false)
  const listStale = useRef(false)
  const lastListRefresh = useRef(0)
  const prevTab = useRef(tab)
  useEffect(() => {
    const changed = jobsSnapshotDiff(jobsSig.current, liveJobs)
    if (!snapInit.current) {   // 첫 스냅샷은 기록만 (목록 탭 자체 로딩과 중복 호출 방지)
      snapInit.current = true
      if (changed && tab !== 'list') listStale.current = true
      return
    }
    if (changed && tab !== 'list') listStale.current = true
    if (tab !== 'list' || listLoading) return
    const due = changed || listStale.current
    if (!due || Date.now() - lastListRefresh.current < 5000) return
    listStale.current = false
    lastListRefresh.current = Date.now()
    void searchList(listMode, listQ, listPage)
  }, [liveJobs, tab, listLoading, listMode, listQ, listPage, searchList])
  // 목록 탭으로 들어오면 쌓인 변경을 쿨다운 없이 1회 즉시 반영
  useEffect(() => {
    const entered = prevTab.current !== 'list' && tab === 'list'
    prevTab.current = tab
    if (!entered || listStale.current === false || listLoading) return
    listStale.current = false
    lastListRefresh.current = Date.now()
    void searchList(listMode, listQ, listPage)
  }, [tab, listLoading, listMode, listQ, listPage, searchList])
  // 따라가는 작업의 실시간 진행 (WS 받으면 즉시, 안 오면 2초 폴링이 메꿈)
  const followedJob = job.stage === 'summarizing' && job.jobId
    ? liveJobs.find((j) => j.job_id === job.jobId) : undefined
  // 추출 대기(문서 미연결 waiting)는 extracting 화면으로 따라가므로 WS 상태로 대기 여부를 본다
  const followedExtractJob = job.stage === 'extracting' && job.jobId
    ? liveJobs.find((j) => j.job_id === job.jobId) : undefined
  // WS 실시간 시작 시각 — running 으로 바뀌면 서버가 갱신하므로 경과가 따라간다
  const liveStartedAt = serverMs(followedJob ?? followedExtractJob)
  const followedProgress = followedJob?.progress
  // 차례를 못 받은 요약 작업(queued/waiting)은 작업공간에 '대기 중…'으로 보여준다
  const followedWaiting = job.stage === 'summarizing' && followedJob != null
    && (followedJob.status === 'queued' || followedJob.status === 'waiting')
  const followedQueueIdx = followedJob ? waitIndex(liveJobs, followedJob) : -1
  const queueNote = followedQueueIdx > 0 ? ` (대기 ${followedQueueIdx + 1}번째)` : ''
  // 차례를 못 받은 추출 작업(waiting)은 작업공간에 '대기 중…'으로 보여준다 (처리중 표시 금지)
  const followedExtractWaiting = followedExtractJob != null && followedExtractJob.status === 'waiting'
  const followedExtractQueueIdx = followedExtractJob ? waitIndex(liveJobs, followedExtractJob) : -1
  const extractQueueNote = followedExtractQueueIdx > 0 ? ` (대기 ${followedExtractQueueIdx + 1}번째)` : ''
  const activeWaitingNote = followedWaiting ? queueNote : followedExtractWaiting ? extractQueueNote : undefined
  // 따라가는 작업의 요약 단계(조각 메모·구간·최종)와 생성 중인 최종 요약 글 — main 의 ?stream=1 진행과 같은 형식 (D24)
  const summaryProgress: ExtractProgress | undefined = job.stage === 'summarizing' && followedProgress
    && typeof followedProgress.step === 'string'
    ? { step: followedProgress.step, page: followedProgress.page ?? 0, pages: followedProgress.pages ?? 0 } : undefined
  const tailDraft = useJobDraft(job.stage === 'summarizing' ? job.jobId : undefined, waitMs((timeoutS * 10 + 60) * 1000))
  const summaryDraft = job.stage === 'summarizing' ? (tailDraft || followedProgress?.draft) : undefined
  // 단계 문구 뒤에 구간 제목 (예: '구간별로 요약 중… 구간 2/5 · 시스템 구성')
  const jobNote = job.stage === 'summarizing' && followedProgress?.title ? ` · ${followedProgress.title}` : ''
  // 알약은 서버 확정 작업만 (업로드·추출·대기·실행 + 읽지 않은 실패). 프론트에서 지어내지 않는다.
  // 실패는 X(읽음 표시) 전까지 남는다 — 타임아웃 나자마자 목록에서 사라지지 않게.
  const liveActive = liveJobs.filter(isPillJob)
  const failedInbox = liveJobs
    .filter((j) => j.status === 'failed' && !acked.has(j.job_id))
    .sort((a, b) => (b.finished_at ?? 0) - (a.finished_at ?? 0))
    .slice(0, 3)
  const pillJobs = [...liveActive, ...failedInbox].slice(0, 8)
  const dismissPillJob = (j: JobInfo) => {
    ackJob(j.job_id)
    if (toastState?.jobId === j.job_id) setToast(null)
  }
  /** 서버 업로드 작업 따라가기: 문서 연결될 때까지 서버 진행률을 보여주고, 열리면 연다.
   *  이 탭에서 올린 게 아니라 파일이 없어도 된다 — 전부 WS·HTTP 확정값으로만 그린다. */
  /** 서버 업로드 작업 따라가기: 문서 연결될 때까지 서버 진행률을 보여주고, 열리면 연다.
   *  이 탭에서 올린 게 아니라 파일이 없어도 된다 — 전부 WS·HTTP 확정값으로만 그린다.
   *  그리는 슬롯은 대상 작업의 방식이다 (칩은 호출자가 정한다). */
  const followUploading = async (target: JobInfo) => {
    const m = target.mode ?? summaryMode
    const request = claim(m)
    setTab('upload')
    clearBlockLink()
    setModeLoading(false)
    setFileError(null)
    setView(m, { result: null })   // 결과 탭은 유지
    setPreviewRequest({ status: 'idle' })
    // 같은 탭에서 올린 파일이면 유지한다 (알약으로 들어가도 파일 칩·시작하기가 살아 있음).
    // 남의 작업(다른 내용)은 비운다.
    let kept: File | null = null
    if (file && target.content_hash) {
      try { if (await sha256Hex(file) === target.content_hash) kept = file } catch { kept = null }
    }
    if (!owned(m, request)) return
    setFile(kept)
    setConverted(null)
    setPreviewDocId(null)   // 문서 미연결: 아직 어느 문서 바이트인지 확정 불가 — 이름으로 추측 금지
    const t0 = serverMs(target) ?? Date.now()
    setViewJob(m, { stage: 'extracting', jobId: target.job_id, uploadPct: 100, startedAt: t0 })
    try {
      const linked = await waitForJobLink(target.job_id, waitMs((timeoutS * 10 + 60) * 1000), (cur) => {
        if (!owned(m, request) || !cur.progress) return
        const p = cur.progress
        updateViewJob(m, (jj) => (jj.stage === 'extracting'
          ? { ...jj, progress: { page: p.page ?? 0, pages: p.pages ?? 0, step: p.step ?? 'extracting' } } : jj))
      })
      if (!owned(m, request)) return
      if (linked.document_id == null) return
      // 이어하기 예약이 이 업로드 것이면 연결되자마자 그 방식으로 요약 시작
      const intent = intentRef.current != null && intentRef.current.jobId === target.job_id
        ? intentRef.current : null
      intentRef.current = null
      if (intent) {
        return runSummary(linked.document_id, intent.mode)   // 서버 자동 등록분과 나란히 진행 (막지 않음)
      }
      openSaved(linked.document_id, linked.file_name, null)
    } catch (e) {
      if (!owned(m, request)) return
      pendingUploadRef.current = null   // 연결 실패 — 이어질 업로드 없음
      afterUploadRef.current = null
      const error = toApiError(e, 'MSG-04')
      if (error.code === 'TIMEOUT') void api.cancelJob(target.job_id).catch(() => {})
      setViewJob(m, { stage: 'error', error })
    }
  }
  /** 알약에서 고른 그 작업을 그대로 따라간다 (같은 문서의 다른 방식과 섞지 않음).
   *  문서 미연결(업로드·추출중)이면 서버 진행률을 따라가다 연결되면 그 문서를 연다. */
  const openJob = (j: JobInfo | null) => {
    // 같은 파일 진행중이면 추적을 유지한다 (연타 붙이기·같은 파일 알약 이동).
    // 다른 파일로 가면 끝. intentRef 는 followUploading 이 연결 때 소비하므로 건드리지 않는다.
    const sameFile = j?.content_hash != null
      && (j.content_hash === pendingUploadRef.current?.hash || j.content_hash === afterUploadRef.current?.hash)
    if (!sameFile) {
      pendingUploadRef.current = null
      afterUploadRef.current = null
    }
    if (!j) { setTab('upload'); return }
    if (j.status === 'failed') {
      // 실패 항목 클릭 → 오류 + 세부 사유를 다시 보여준다 (X 전까지 유지되는 그 알림)
      setToast(j.error?.message || MSG['MSG-04'], j.job_id, j.error?.detail || null)
      return
    }
    // 알약 탐색은 그 작업의 방식 화면으로 간다 (칩 이동 + 그 슬롯 따라가기)
    if (j.mode) setSummaryMode(j.mode)
    if (j.document_id == null) {
      if (j.status === 'uploading' || j.status === 'extracting' || j.status === 'waiting') { void followUploading(j); return }
      setTab('upload')
      return
    }
    if (isFollowableJob(j)) { resetOtherSlotIfDifferent(j.mode ?? summaryMode, j.document_id); void followJob(j, true); return }
    void openSaved(j.document_id, j.file_name, j.mode ?? null)
  }
  const blockedReason = savedLoading || modeLoading ? '문서를 불러오는 중입니다'
    : job.stage === 'done' && !modeChanged ? "이미 이 방식으로 요약했습니다. 요약 방식을 바꾸거나 '새 문서 요약'으로 새로 시작하세요"
    : !file && docId === undefined ? '파일을 먼저 선택하세요' : shownFileError ? '선택한 파일을 사용할 수 없습니다' : null

  return (
    <div className="app">
      <Header tab={tab} onTab={setTab} onHome={goHome} fakeMode={cfg?.ai.mode === 'fake'}
        jobPill={pillJobs.length > 0
          ? <JobPill jobs={pillJobs} totalActive={shownTotal} connected={jobsConnected} onOpen={openJob} orderJobs={liveActive} onDismiss={dismissPillJob} />
          : undefined}
        homeTitle={busy ? '처음 화면으로 (진행 중인 작업은 계속됩니다)' : '처음 화면으로'}
        center={tab === 'upload' && showWorkspace ? (
          <CompactBar
            file={file} accept={allowed.join(',')}
            busy={busy} canSubmit={canSubmit} submitBlockedReason={blockedReason}
            onFile={chooseFile} loading={savedLoading}
            summaryMode={summaryMode} onSummaryMode={chooseSummaryMode}
            onSubmit={() => run(docId !== undefined && (job.stage === 'idle' || job.stage === 'error' || job.stage === 'done'))}
          />
        ) : tab === 'list' ? (
          <SearchIsland
            q={listQ} mode={listMode} loading={listLoading}
            onQ={setListQ} onMode={setListMode}
            onSubmit={() => searchList(listMode, listQ, 1)}
          />
        ) : undefined} />
      {cfgError && (
        <div className="banner err">{cfgError} <button className="btn sm" onClick={loadConfig}>다시 연결</button></div>
      )}
      {toast && (
        <div className={`toast${toastState?.jobId ? ' err' : ''}`}>
          <span>{toast}</span>
          {toastState?.detail ? (
            <details className="toast-detail">
              <summary>자세히</summary>
              <div className="toast-detail-body">{toastState.detail}</div>
            </details>
          ) : null}
          <button type="button" className="toast-x" aria-label="알림 닫기" onClick={dismissToast}>×</button>
        </div>
      )}
      <ModelPanel cfg={cfg} onRefresh={loadConfig} />

      {tab === 'list' ? (
        <DocumentList
          rows={listRows} mode={listMode} page={listPage} pages={listPages} total={listTotal}
          loading={listLoading} error={listError} note={listNote}
          deletingKey={deletingKey} onRemove={removeListRow} jobsByDoc={liveByDoc}
          selectable={listMode === 'keyword'} selected={selected}
          onToggle={(k) => setSelected((prev) => toggleKey(prev, k))}
          onToggleAll={(keys) => setSelected((prev) => {
            const next = new Set(prev)
            if (keys.length > 0 && keys.every((k) => next.has(k))) keys.forEach((k) => next.delete(k))
            else keys.forEach((k) => next.add(k))
            return next
          })}
          onClear={() => setSelected(new Set())}
          bulkDeleting={bulkDeleting} onRemoveSelected={removeSelected}
          activeJobs={liveJobs} onOpenJob={openJob}
          reindexingId={reindexingId} onReindex={reindexListRow}
          onOpen={openSaved} onPage={(p) => searchList(listMode, listQ, p)}
        />
      ) : (
        <>
          <UploadCard
            file={file} fileError={shownFileError} accept={allowed} maxMb={maxMb}
            busy={busy} canSubmit={canSubmit} submitBlockedReason={blockedReason}
            onFile={chooseFile} onOpenSaved={openSaved} compact={showWorkspace}
            summaryMode={summaryMode} onSummaryMode={chooseSummaryMode}
            // 업로드가 끝난 문서(목록에서 연 요약 전 문서, 요약 실패 후 모델을 바꾼 경우)는 요약(IF-02)만 다시
            // 결과 화면에서 요약 방식만 바꾼 경우도 업로드 없이 요약만 다시
            onSubmit={() => run(docId !== undefined && (job.stage === 'idle' || job.stage === 'error' || job.stage === 'done'))}
          />
          {showWorkspace && (
          <div className="workspace" ref={workspace} style={{ gridTemplateColumns: `${shownPreviewW}px 16px minmax(0, 1fr)` }}>
            <aside className="card preview-card">
              <PdfPreview key={`${previewDocId ?? 'local'}:${previewFile ? `${previewFile.name}:${previewFile.size}:${previewFile.lastModified}` : 'none'}`}
                request={previewRequest} file={previewFile} onInfo={converted ? undefined : setPreview}
                // 결과가 화면에 있을 때만 블록을 원문과 잇는다 (다시 요약하는 중에는 눌러도 갈 곳이 없음)
                onBlockHover={linkedDoc ? (block) => setHoveredBlock(block ? blockId(linkedDoc.document_id, block) : null) : undefined}
                onBlockClick={linkedDoc ? (block) => {
                  setBlockNavigation({ id: blockId(linkedDoc.document_id, block) })
                  setView(summaryMode, { resultTab: 'keywords' })
                } : undefined}
                overlayPages={result && previewFile && previewDocId != null && previewDocId === result.document_id ? result.pages : null} />
            </aside>
            <Splitter width={shownPreviewW} min={PREVIEW_MIN} max={maxPreviewW} defaultWidth={autoPreviewW} onChange={changePreviewW} />
            <main className="card result-card">
              {savedLoading && <div className="placeholder" role="status">문서 불러오는 중…</div>}
              {job.stage === 'idle' && !result && (
                <div className="placeholder">
                  {job.docId !== undefined ? '아직 요약하지 않은 문서입니다. 시작하기를 누르세요.'
                    : '파일을 선택하고 시작하기를 누르면 여기에 결과가 나옵니다.'}
                </div>
              )}
              {job.stage === 'awaiting' && !result && (
                <div className="placeholder">
                  {file ? `${MODE_LABEL[job.mode]} 요약을 시작하려면 시작하기를 누르세요.`
                    : '파일을 선택하고 시작하기를 누르면 여기에 결과가 나옵니다.'}
                </div>
              )}
              {(job.stage === 'uploading' || job.stage === 'extracting' || job.stage === 'summarizing') && (
                <Processing stage={job.stage} uploadPct={job.uploadPct} extractKind={extractKind} startedAt={liveStartedAt ?? job.startedAt}
                  progress={summaryProgress ?? job.progress} draft={summaryDraft} summaryMode={summaryMode}
                  jobNote={activeWaitingNote != null ? '' : jobNote} waitingNote={activeWaitingNote} />
              )}
              {job.stage === 'error' && <ErrorState error={job.error} onRetry={() => run(job.docId !== undefined)} />}
              {job.stage === 'done' && result && (
                <>
                  <div className="result-tabs">
                    <button className={resultTab === 'summary' ? 'active' : ''} onClick={() => setView(summaryMode, { resultTab: 'summary' })}>요약</button>
                    <button className={resultTab === 'keywords' ? 'active' : ''} onClick={() => setView(summaryMode, { resultTab: 'keywords' })}>키워드</button>
                  </div>
                  {resultTab === 'summary' ? <SummaryView doc={result} onNew={reset} /> : <KeywordView doc={result} activeBlock={hoveredBlock} blockNavigation={blockNavigation} onNavigated={() => setBlockNavigation(null)} />}
                </>
              )}
            </main>
          </div>)}
        </>
      )}
    </div>
  )
}
