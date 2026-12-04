// 화면 흐름 (화면 정의서 2장): SCR-01 업로드 → SCR-02 처리 중 → 성공: SCR-03/04 결과 · 실패: 오류 → 다시 시도
//                              SCR-05 문서 목록 → 저장된 결과 열기(다시 요약하지 않음)
import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, toApiError } from './api/client'
import type { ClientConfig, DocumentDetail, JobInfo, SummaryMode } from './api/types'
import { useJobDraft } from './lib/useJobDraft'
import { useJobs, waitForJob, waitForJobLink } from './lib/useJobs'
import { loadAcked, saveAcked } from './lib/acked'
import { toggleKey } from './lib/selection'
import { POLICY, legacyWaitMs } from './lib/policy'
import { blankSlotPreview, blankSlotPreviewMap, isBlankSlotPreview, resolvePreviewFile, type SlotPreview } from './lib/preview'
import { isFollowableJob, isPillJob, jobsByDoc, jobsSnapshotDiff, siblingSyncAllowed, toggleDocId, waitIndex } from './lib/jobs'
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
import { DEFAULT_EXTS, checkFile, isHwp, isOffice } from './lib/files'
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
  // 시작 전 선택 파일(공유). 슬롯에 파일이 없으면 이걸 쓴다 — 토글해도 고른 파일이 유지된다.
  const [sharedFile, setSharedFile] = useState<File | null>(null)
  // 슬롯별 파일 스냅샷. 실행 시작 시점에 그 슬롯 파일로 고정한다 — 나중에 다른 슬롯에서
  // 고른 파일이 이 슬롯 화면(미리보기·진행 표시)에 섞이지 않게. 시작 전엔 비어 있어 공유 선택을 쓴다.
  const [slotFile, setSlotFile] = useState<Record<SummaryMode, File | null>>({ default: null, sections: null })
  const slotFileRef = useRef<Record<SummaryMode, File | null>>({ default: null, sections: null })
  const setSlotFileOf = (mm: SummaryMode, f: File | null) => {
    slotFileRef.current[mm] = f
    setSlotFile((cur) => (cur[mm] === f ? cur : { ...cur, [mm]: f }))
  }
  const [fileError, setFileError] = useState<string | null>(null)
  /** 슬롯별 원본 불러오기 상태. 전역으로 두면 다른 슬롯 작업의 로딩·오류가 이 화면에 덧씌워진다. */
  type PreviewRequest = { status: 'idle' | 'loading' } | { status: 'error'; message: string }
  const blankPreviewRequest = (): PreviewRequest => ({ status: 'idle' })
  const [previewRequest, setPreviewRequest] = useState<Record<SummaryMode, PreviewRequest>>({
    default: blankPreviewRequest(), sections: blankPreviewRequest(),
  })
  const setPreviewRequestOf = (m: SummaryMode, r: PreviewRequest) =>
    setPreviewRequest((cur) => (cur[m] === r ? cur : { ...cur, [m]: r }))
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
  // UUID 통일 식별자. 작업은 서버 발급 job_id 로만 잇는다 — 내용(해시)·이름으로 "누구"를 찾지 않는다.
  // 파일 선택 번호: 고를 때마다 1씩 증가. 같은 선택의 중복 시작(연타)은 무시하고, 새 선택(재첨부)은 새 작업으로 등록한다.
  const filePickSeq = useRef(0)
  const runSlotSeq = useRef(0)   // 가드 키 세대 (만료 타이머가 새 등록을 지우지 않게 대조용)
  // 진행중인 시작(run) 키 집합: `pick:{선택}:{방식}` · `doc:{문서ID}:{방식}` · `sum:{문서ID}:{방식}`.
  // 같은 키의 중복 시작은 무시한다 ( finally 에서 해제).
  // 진행중인 시작(run) 키 → 등록 시각. 등록(작업 UUID 확보)되면 바로 지우므로 평소엔 수 초만 산다.
  // 등록 전 단계가 runGuardTtlMs 를 넘기면 만료된 것으로 보고 무시한다 (무기한 "이미 대기중" 방지).
  // 등록 이후의 같은 문서·방식 중복 시작은 runSummary 쪽 서버 재사용(create_or_reuse)이 막는다.
  const activeRuns = useRef(new Map<string, number>())
  // 시작 중복 가드: 키가 살아 있으면 false (이미 진행중). 등록(작업 UUID 확보)되면 호출자가 바로 지우므로
  // 평소엔 수 초만 산다. 수명(runGuardTtlMs)이 다하면 만료된 것으로 보고 무시한다 (무기한 "이미 대기중" 방지).
  const takeRunSlot = (runKey: string): boolean => {
    if (activeRuns.current.has(runKey)) return false
    const token = (runSlotSeq.current += 1)
    activeRuns.current.set(runKey, token)
    setTimeout(() => {
      if (activeRuns.current.get(runKey) === token) activeRuns.current.delete(runKey)
    }, POLICY.runGuardTtlMs)
    return true
  }
  // 같은 선택의 업로드 공유 기록: {선택 번호, 업로드 작업 UUID(전송 등록 전이면 null)}.
  // 같은 선택이면 업로드(추출)는 하나만 돌린다 — 바이트만 공유하고 화면은 각자 그린다.
  // 다른 선택(재첨부)은 pick 이 달라서 절대 섞이지 않는다.
  const uploadTrackRef = useRef<{ pick: number; jobId: string | null } | null>(null)
  // 선택 시점 적재 (전송과 처리의 분리): 고르는 즉시 바이트만 올리고 upload UUID를 받아둔다.
  // 시작하기는 process 로 처리만 트리거한다. 적재 실패·만료해도 시작은 직접 올리기로 폴백한다.
  const stagedRef = useRef<{ pick: number; uploadId: string; file: File } | null>(null)
  const stageSeq = useRef(0)
  const stagePromiseRef = useRef<Promise<unknown> | null>(null)
  /** 적재 정리 (파일 변경·홈 이동 시 — 진행중 적재 무효화 + 서버 파일 취소) */
  const clearStaged = () => {
    stageSeq.current += 1   // 진행중 적재 응답은 버린다 (늦게 와도 stagedRef 를 덮지 않게)
    const st = stagedRef.current
    stagedRef.current = null
    stagePromiseRef.current = null
    if (st) void api.unstage(st.uploadId).catch(() => {})
  }
  /** 슬롯별 미리보기 정보(쪽수·OCR 여부). 전역이면 다른 슬롯 파일의 쪽수·종류가 이 화면 판정에 섞인다. */
  const blankPreviewInfo = () => ({ pages: 1, needsOcr: false })
  const [previewInfo, setPreviewInfo] = useState<Record<SummaryMode, { pages: number; needsOcr: boolean }>>({
    default: blankPreviewInfo(), sections: blankPreviewInfo(),
  })
  const setPreviewInfoOf = (m: SummaryMode, i: { pages: number; needsOcr: boolean }) =>
    setPreviewInfo((cur) => (cur[m].pages === i.pages && cur[m].needsOcr === i.needsOcr ? cur : { ...cur, [m]: i }))
  /** 슬롯별 서버 원본 미리보기. 슬롯 파일(slotFile)이 사용자가 고른 로컬 파일 전용 — 서버 바이트는 절대 넣지 않는다
   *  (서명 불일치 업로드·해시 오염 방지). HWP·Office 변환본은 converted, PDF 원본은 serverFile.
   *  슬롯별 분리: 기본·구간별에 다른 문서를 열어도 미리보기가 엇갈리지 않는다. */
  const [slotPreview, setSlotPreview] = useState<Record<SummaryMode, SlotPreview>>({
    default: blankSlotPreview(), sections: blankSlotPreview(),
  })
  const previewOf = (m: SummaryMode) => slotPreview[m]
  const setPreviewOf = (m: SummaryMode, p: SlotPreview) =>
    setSlotPreview((cur) => (cur[m] === p ? cur : { ...cur, [m]: p }))
  const clearPreviewOf = (m: SummaryMode) =>
    setSlotPreview((cur) => (isBlankSlotPreview(cur[m]) ? cur : { ...cur, [m]: blankSlotPreview() }))
  const [summaryMode, setSummaryMode] = useState<SummaryMode>('default')       // 요약 방식: 기본 / 구간별
  const [modeLoading, setModeLoading] = useState(false)                       // 저장된 다른 방식 결과로 바꾸는 중
  // 아래 job/result/resultTab 은 읽기 전용 별칭이다 (쓰기는 setView* 로 방식 슬롯에 — 공유 화면 없음).
  const view = views[summaryMode]
  const job = view.job
  const result = view.result
  const resultTab = view.resultTab
  const sp = slotPreview[summaryMode]   // 지금 보고 있는 슬롯의 미리보기 (렌더는 이것만 쓴다)
  // 지금 슬롯의 파일: 실행 중이면 시작 때 고정한 스냅샷, 시작 전이면 공유 선택 (토글해도 유지).
  // 단, 슬롯에 서버 문서가 있으면(열람·결과·진행중) 공유 선택으로 폴백하지 않는다 —
  // 저장 문서를 열었는데 엉뚱한 선택 파일이 결과 밑에 뜨는 오염 방지 (openSaved가 슬롯 파일을 비운 뒤).
  const slotDocId = ('docId' in job ? job.docId : undefined) ?? result?.document_id ?? sp.docId ?? null
  const sf = slotFile[summaryMode] ?? (slotDocId == null ? sharedFile : null)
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
  // 요약 작업 실시간 구독 (WS 대기열·이어보기). 문서 연결 대기는 waitForJobLink(HTTP)가 맡는다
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
    setPreviewRequestOf(m, { status: 'loading' })
    if (!keepFile) setSlotFileOf(m, null)   // 같은 화면 토글은 들고 있는 파일을 유지한다
    clearPreviewOf(m)   // 이 슬롯의 서버 미리보기만 비운다 (다른 슬롯은 건드리지 않음)
    // 경과는 로컬 시작이 아니라 서버 확정값으로 — 나갔다 들어와도 초기화되지 않음
    setViewJob(m, { stage: 'summarizing', docId, jobId: j0.job_id, uploadPct: 100, startedAt: serverMs(j0) ?? Date.now() })
    const office = isHwp({ name: j0.file_name }) || isOffice({ name: j0.file_name })
    void api.original(docId, j0.file_name).then(
      (original) => {
        if (!owned(m, request)) return
        // 서버 바이트는 file 에 넣지 않는다 — file 은 사용자가 고른 로컬 파일 전용.
        // HWP·Office 변환본은 converted, PDF 원본은 serverFile (이 슬롯에만 귀속)
        setPreviewOf(m, office
          ? { docId, converted: original, serverFile: null }
          : { docId, converted: null, serverFile: original })
        setPreviewRequestOf(m, { status: 'idle' })
      },
      (e) => {
        if (!owned(m, request)) return
        const error = toApiError(e)
        setPreviewRequestOf(m, { status: 'error', message: error.code === 'HTTP_404' || error.code === 'NOT_FOUND'
          ? '원본 파일을 찾을 수 없습니다' : '원본 파일을 불러오지 못했습니다. 잠시 후 다시 열어 주세요.' })
      })
    try {
      const j = j0.status === 'done' || j0.status === 'failed' ? j0 : await waitForJob(j0.job_id, waitMs(legacyWaitMs(timeoutS, 10)))
      if (!owned(m, request)) return
      if (j.status === 'failed' || !j.result) {
        const err = j.error
        throw toApiError({ response: { data: { error: err ?? undefined }, status: 502 } }, 'MSG-04')
      }
      const want = (j.mode ?? m) as SummaryMode
      const detail = await api.detail(docId, want)
      if (!owned(m, request)) return
      // 서버 detail fallback(그 방식 결과 없음 → 가장 최근 결과)이면 다른 방식 화면이 들어가
      // 두 슬롯이 같은 화면을 보여준다 — 저장하지 않고 에러로 닫는다
      if (detail.summary?.mode !== want) {
        throw toApiError({ response: { data: { error: j.error ?? undefined }, status: 502 } }, 'MSG-04')
      }
      setView(m, { result: detail })   // 결과 탭은 유지 (키워드 보고 있었으면 키워드에 그대로)
      setViewJob(m, { stage: 'done', docId })
      setToast(MSG['MSG-08'])
      setTimeout(() => setToast(null), POLICY.toastMs)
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
  // 대기 타임아웃은 서버 기한(job_timeout_s)을 따른다. +60초는 WS 뭉치 여유.
  // 프론트는 기한을 정하지 않고 서버 결과를 기다리기만 한다 (구 서버는 예전 추측식).
  const waitMs = (legacyMs: number): number =>
    cfg?.job_timeout_s != null ? (cfg.job_timeout_s + POLICY.serverSlackS) * 1000 : legacyMs
  const allowed = cfg?.allowed_exts ?? DEFAULT_EXTS
  const maxMb = cfg?.max_upload_mb ?? 20
  const timeoutS = cfg?.ai_timeout_s ?? 600

  const chooseFile = (f: File) => {
    filePickSeq.current += 1   // 명시적 첨부 (연타 vs 재첨부 판정용 — 취소된 선택은 호출 안 됨)
    const cm = summaryMode   // 고른 파일은 보고 있는 슬롯에 귀속된다
    // 고르는 즉시 형식·크기 검사 (MSG-01/02). HWP 는 서버에 변환기가 없으면 미리 막는다
    const err = checkFile(f, allowed, maxMb)
      ?? (isHwp(f) && cfg?.hwp?.available === false ? HWP_UNAVAILABLE : null)
      ?? (isOffice(f) && cfg?.office?.available === false ? OFFICE_UNAVAILABLE : null)
    clearBlockLink()
    claim(cm)   // 이 슬롯의 늦은 응답만 무효화
    clearStaged()   // 이전 파일의 적재도 버린다 (서버 파일까지 취소)
    uploadTrackRef.current = null   // 새 선택: 이전 선택의 업로드 공유 기록은 폐기
    // 새 파일 = 새 부모 UUID. 다른 슬롯이 들고 있던 이전 파일 화면(진행중 포함)도 비운다 —
    // 부모가 바뀌었는데 옛날 진행·결과가 보이면 다른 파일인 줄 모르고 섞인다.
    // 끊긴 실행은 서버에서 계속 가고 알약·완료 알림으로 보인다. 실패한 선택(err)에서는 유지.
    if (!err) {
      const om: SummaryMode = cm === 'default' ? 'sections' : 'default'
      claim(om)   // 늦은 응답이 리셋 화면을 덮지 않게
      setSlotFileOf(om, null)
      clearPreviewOf(om)
      setView(om, idleView())
    }
    setModeLoading(false)
    setPreviewRequestOf('default', { status: 'idle' })
    setPreviewRequestOf('sections', { status: 'idle' })
    setFileError(err)
    setSharedFile(err ? null : f)
    setSlotFileOf(cm, err ? null : f)
    if (!err && f) {
      const ff = f
      // 선택 즉시 바이트만 적재 (작업 미등록 — 시작하기가 처리만 트리거한다)
      const seq = stageSeq.current
      const p = api.stage(ff, { timeoutMs: POLICY.uploadTimeoutMs }).then(
        (st) => {
          if (stageSeq.current !== seq) { void api.unstage(st.upload_id).catch(() => {}); return }   // 이미 다른 파일로 넘어감
          stagedRef.current = { pick: filePickSeq.current, uploadId: st.upload_id, file: ff }
        },
        () => { if (stageSeq.current === seq) stagedRef.current = null },   // 실패 → 시작 때 직접 올림
      )
      stagePromiseRef.current = p
    }
    clearPreviewOf(cm)   // 고른 파일은 아직 문서가 아님 — 이름 기준 매칭 금지
    setView(cm, idleView())   // 시작 전으로 (다른 슬롯 잔재는 위에서 함께 정리됨)
  }

  /** 그 슬롯 문서의 서버 원본을 미리보기로 둔다 (HWP·Office 는 변환 PDF, PDF 는 원본).
   *  요약이 어떤 경로로 완료돼도 (시작/따라가기/이어보기/방식 전환) 보장한다.
   *  이미 그 문서 바이트를 들고 있으면 다시 받지 않는다 (토글 반복 다운로드 방지). */
  const ensureConverted = (doc: { document_id: number; file_name: string; file_type: string },
    m: SummaryMode, isOwned?: () => boolean) => {
    if (previewOf(m).docId === doc.document_id) return
    void api.original(doc.document_id, doc.file_name).then(
      // 변환본·문서 ID는 한 쌍으로만 갱신 (이름이 같은 다른 문서와 섞지 않게)
      (original) => {
        if (isOwned && !isOwned()) return
        setPreviewOf(m, (doc.file_type === 'hwp' || doc.file_type === 'office')
          ? { docId: doc.document_id, converted: original, serverFile: null }
          : { docId: doc.document_id, converted: null, serverFile: original })
      },
      () => undefined,   // 실패해도 결과는 보임 (기존 동작 유지)
    )
  }

  /** 요약 작업 존재 보장 (멱등 — 진행중이면 서버가 이어쓰기한다). 화면은 건드리지 않는다.
   *  링크까지 간 실행이 화면 주인을 잃었을 때, 요약 등록까지는 책임지고 넘긴다
   *  (주인 없는 채로 멈춘 스피너 + 등록 누락 방지). */
  const ensureSummary = async (id: number, mode: SummaryMode): Promise<void> => {
    const runKey = `sum:${id}:${mode}`
    if (!takeRunSlot(runKey)) return   // 다른 실행이 등록·따라가기 중 — 조용히 양보
    try {
      await api.createJob({ documentId: id, mode })
    } catch { /* 다음 기회에 — 화면은 호출자가 정한다 */ }
    finally {
      activeRuns.current.delete(runKey)
    }
  }

  /** 요약 등록→완료 대기→결과 로드 (문서 확정 후 공용 흐름).
   *  그 방식 슬롯에만 쓴다 — 다른 방식 화면을 건드리지 않는다 (막지 않고 나란히 진행).
   *  칩은 호출자가 정한다 — 시작이 바꾸지 않는다. 끝난 쪽은 그 방식 화면에, 보는 중이 아니면 토스트로 알린다. */
  const runSummary = async (id: number, mode: SummaryMode) => {
    // 연타 가드: 같은 문서·방식으로 요약중인 run 이 있으면 무시한다 (UUID 통일).
    const runKey = `sum:${id}:${mode}`
    if (!takeRunSlot(runKey)) {
      setToast('이미 대기중인 파일입니다')
      setTimeout(() => setToast(null), POLICY.toastMs)
      return
    }
    const startedAt = Date.now()
    const request = claim(mode)
    clearBlockLink()
    let summaryJobId: string | null = null   // 타임아웃 시 서버 취소용
    try {
      // 작업 큐에 등록 후 완료까지 대기 (WS 실시간). 동시 요청은 서버에서 순차 처리.
      const created = await api.createJob({ documentId: id, mode })
      summaryJobId = created.job_id
      activeRuns.current.delete(runKey)   // 등록됨 — 이후 중복은 서버 재사용이 막는다
      // 같은 문서·방식의 낡은 실패 알림은 새 등록이 대체한다 (읽음 표시)
      for (const f of liveJobs) {
        if (f.status === 'failed' && f.document_id === id && f.mode === mode) ackJob(f.job_id)
      }
      if (!owned(mode, request)) return
      setViewJob(mode, { stage: 'summarizing', docId: id, jobId: created.job_id, uploadPct: 100, startedAt: serverMs(created) ?? startedAt })
      const finished = await waitForJob(created.job_id, waitMs(legacyWaitMs(timeoutS, mode === 'sections' ? 10 : 3)))
      if (!owned(mode, request)) return
      if (finished.status === 'failed' || !finished.result) {
        throw toApiError({ response: { data: { error: finished.error ?? undefined }, status: 502 } }, 'MSG-04')
      }
      const detail = await api.detail(id, mode)
      if (!owned(mode, request)) return
      // 서버 detail 은 그 방식 결과가 없으면 가장 최근 결과를 돌려준다 (fallback) —
      // 검증 없이 두면 기본 결과가 구간별 슬롯에 들어가 두 방식이 같은 화면을 보여준다
      if (detail.summary?.mode !== mode) {
        throw toApiError({ response: { data: { error: undefined }, status: 502 } }, 'MSG-04')
      }
      setView(mode, { result: detail })   // 결과 탭은 유지
      setViewJob(mode, { stage: 'done', docId: id })
      ensureConverted(detail, mode, () => owned(mode, request))
      setToast(MSG['MSG-08'])
      setTimeout(() => setToast(null), POLICY.toastMs)
    } catch (e) {
      if (!owned(mode, request)) return
      const error = toApiError(e, 'MSG-04')
      if (error.code === 'TIMEOUT' && summaryJobId) void api.cancelJob(summaryJobId).catch(() => {})
      setViewJob(mode, { stage: 'error', docId: id, error })
    } finally {
      activeRuns.current.delete(runKey)
    }
  }

  /** 시작하기 / 다시 시도. summaryOnly: 업로드가 이미 끝났으면 IF-02 만 다시.
   *  UUID 통일: 작업은 서버 발급 job_id 로만 잇는다. 내용(해시)·이름·문서ID로 "누구"를 찾지 않는다.
   *  연타(같은 선택·같은 방식의 중복 시작)는 무시하고, 재첨부(새 선택)·다른 방식은 막지 않는다. */
  const run = async (summaryOnly: boolean) => {
    if (job.stage === 'loading') return
    const m = summaryMode   // 시작 시점 방식에 고정 — 진행 중 토글이 바꿔도 이 실행은 이 방식 슬롯에 그린다
    const myPick = filePickSeq.current
    const docIdHint = summaryOnly && 'docId' in job ? job.docId : undefined
    const runKey = summaryOnly ? `doc:${docIdHint ?? '?'}:${m}` : `pick:${myPick}:${m}`
    if (!takeRunSlot(runKey)) {
      setToast('이미 대기중인 파일입니다')
      setTimeout(() => setToast(null), POLICY.toastMs)
      return
    }
    try {
      let docId = docIdHint
      const request = claim(m)   // 이후 실행은 여기서 주인이 바뀐다. 위 조기반환은 화면을 건드리지 않음
      // 시작 피드백: 어느 방식으로 시작했는지 바로 보여준다 (토글만 하고 시작 안 누른 경우와 구분됨)
      setToast(`${MODE_LABEL[m]} 요약을 시작합니다`)
      setTimeout(() => setToast(null), POLICY.toastMs)
      if (summaryOnly && docId != null) {
        // 이 슬롯이 따라가던 작업(UUID)이 살아 있으면 그대로 따라간다.
        // 따라가기로 위임하면 가드 키는 푼다 — 이후 시작은 따라가기·서버 재사용으로 수렴한다.
        const trackedId = 'jobId' in job ? job.jobId : undefined
        const tracked = trackedId ? liveJobs.find((j) => j.job_id === trackedId) : undefined
        if (tracked && isFollowableJob(tracked)) {
          setToast(MSG['MSG-09'])
          setTimeout(() => setToast(null), POLICY.toastMs)
          activeRuns.current.delete(runKey)
          void followJob(tracked, true)
          return
        }
        // 슬롯이 모르는 진행중이면 서버에 확인 (같은 문서·같은 방식만) — 있으면 그 UUID를 따라간다
        try {
          const active = await api.activeJob(docId, m)
          if (active && active.mode === m && isFollowableJob(active) && owned(m, request)) {
            activeRuns.current.delete(runKey)
            void followJob(active, true)
            return
          }
        } catch { /* 조회 실패 — 아래에서 요약 등록으로 */ }
        if (!owned(m, request)) return
        activeRuns.current.delete(runKey)
        return runSummary(docId, m)
      }
    const startedAt = Date.now()
    clearBlockLink()                                       // 같은 문서를 다시 요약해도 예전 블록 강조·이동이 남지 않게
    try {
      if (docId === undefined) {
        // 시작 파일: 이 슬롯 스냅샷 우선, 없으면 공유 선택 (토글해도 시작 전 선택은 유지된다).
        const srcFile = slotFile[m] ?? sharedFile
        if (!srcFile) return   // 화면 파일이 바뀌어도 이 실행은 처음 고른 파일로 간다
        setSlotFileOf(m, srcFile)   // 이 슬롯 파일로 고정 — 나중에 다른 슬롯에서 골라도 안 바뀐다
        // 같은 선택이면 업로드(추출)는 하나만 돌린다. 바이트만 공유하고 화면은 각자 그린다 —
        // 빌린 쪽은 부모 진행을 미러링하지 않고 대기 화면을 보여준다 (동일 화면 오염 방지).
        // 서버가 FIFO 로 순차 처리하므로 먼저 온 순서대로 추출·요약된다.
        // 같은 선택·같은 방식의 연타 중복은 위 runKey 가드가 막는다 (가드는 실행 끝까지 유지).
        clearPreviewOf(m)   // 새 업로드: 이 슬롯의 서버 미리보기는 무효 (이름이 같아도 섞지 않게)
        setViewJob(m, { stage: 'uploading', jobId: undefined, uploadPct: 0, startedAt })
        // 전송은 선택 시점에 이미 적재됨 — 시작하기는 처리만 트리거한다 (전송·워커 큐 분리).
        // 적재가 아직 끝나지 않았으면 끝날 때까지 기다린다 (같은 바이트를 또 올리지 않게).
        // 적재 실패·만료면 여기서 직접 올린다 (예전 경로 폴백).
        // 응답 없이 멈춘 적재도 상한을 넘기면 만료로 보고 진행한다 (무한 대기 방지).
        const stageWait = stagePromiseRef.current
        if (stageWait) {
          await Promise.race([
            stageWait.catch(() => {}),
            new Promise((r) => setTimeout(r, POLICY.stageWaitMs)),
          ])
        }
        if (!owned(m, request) || filePickSeq.current !== myPick) return
        // 같은 선택의 첫 실행이 전송 등록 중이면 등록될 때까지 bounded 대기한다 (중복 업로드 방지).
        // 상한을 넘기면(첫 실행 소실 등) 직접 만든다 — 무한 대기 없음.
        {
          const t0 = Date.now()
          for (;;) {
            if (!owned(m, request)) return
            const k = uploadTrackRef.current
            if (!k || k.pick !== myPick || k.jobId) break
            if (Date.now() - t0 > POLICY.uploadTimeoutMs) break
            await new Promise((r) => setTimeout(r, 250))
          }
        }
        if (!owned(m, request) || filePickSeq.current !== myPick) return
        // 부모가 있으면 서버에서 한 번 확인하고 빌린다. 연결됐으면 대기 없이 요약으로,
        // 사라졌으면(서버 재시작 등) 기록을 비우고 아래에서 직접 만든다.
        let upJobId: string | null = null
        let isOwner = false
        {
          const known = uploadTrackRef.current
          if (known && known.pick === myPick && known.jobId) {
            try {
              const cur = await api.job(known.jobId)
              if (!owned(m, request) || filePickSeq.current !== myPick) return
              if (cur.status === 'failed' || cur.error) {
                if (uploadTrackRef.current === known) uploadTrackRef.current = null
              } else {
                upJobId = known.jobId
                setViewJob(m, { stage: 'extracting', jobId: undefined, uploadPct: 100, startedAt })
                // 다른 방식이면 문서 연결을 기다리지 않고 미리 대기열에 올린다 (추출 중에도 알약 대기로 바로 보임).
                // 연결되면 서버가 이 예약을 요약 대기열로 풀고, 아래 runSummary 가 이어받으므로 중복 등록되지 않는다.
                // 실패해도 아래 연결-후-등록 경로가 그대로 받는다.
                if (cur.document_id == null && (cur.mode ?? 'default') !== m) {
                  void api.createJob({ uploadJobId: known.jobId, mode: m }).catch(() => {})
                }
              }
            } catch (e) {
              if (!owned(m, request) || filePickSeq.current !== myPick) return
              const code = toApiError(e).code
              if (code === 'HTTP_404' || code === 'NOT_FOUND' || code === 'CANCELLED') {
                if (uploadTrackRef.current === known) uploadTrackRef.current = null
              } else {
                // 일시 오류 — 빌린 대로 두고 연결 대기는 아래 폴링이 담당한다
                upJobId = known.jobId
                setViewJob(m, { stage: 'extracting', jobId: undefined, uploadPct: 100, startedAt })
              }
            }
          }
        }
        if (upJobId == null) {
          // 부모 없음 — 이 실행이 부모를 만든다: 먼저 기록(전송중 표시) 후 업로드한다.
          uploadTrackRef.current = { pick: myPick, jobId: null }
          const up = await (async () => {
            const st = stagedRef.current
            if (st && st.file === srcFile) {   // 적재된 바이트가 이 슬롯 파일과 같은 객체일 때만 쓴다
              try {
                const p = await api.processStaged(st.uploadId, m)
                stagedRef.current = null   // 소진 — 먼저 시작한 실행이 소비한다
                return { job_id: p.job_id }
              } catch (e) {
                const code = toApiError(e).code
                if (code !== 'HTTP_404' && code !== 'NOT_FOUND') throw e
                stagedRef.current = null   // 적재 만료(서버 재시작 등) — 아래에서 직접 올림
              }
            }
            // 202 즉시 반환 — 추출·요약은 서버 워커가 순차 처리. 연결되면 문서 번호가 나온다
            return api.upload(srcFile, {
              timeoutMs: POLICY.uploadTimeoutMs,   // HTTP 전송만 기다린다 (추출 대기는 아래 waitForJobLink 가 서버 기한으로)
              mode: m,   // 접수 때 확정 — 단일 작업 레코드로 업로드~요약까지 연결되므로 추출 완료 후 이 방식으로 바로 요약한다
              // 이 실행이 아직 화면 주인일 때만 진행을 그린다 — 처리 중에 다른 파일을 올리면(대기열) 예전 업로드의
              // 진행(예: 쪽 8/10)이 새 파일 화면에 섞여 들어가던 것 방지
              onProgress: (pct) => { if (owned(m, request)) updateViewJob(m, (j) => (j.stage === 'uploading' ? { ...j, uploadPct: pct } : j)) },
              onUploaded: () => { if (owned(m, request)) updateViewJob(m, (j) => (j.stage === 'uploading' ? { ...j, stage: 'extracting' } : j)) },
            })
          })()
          if (!owned(m, request) || filePickSeq.current !== myPick) return
          upJobId = up.job_id   // 서버 발급 UUID — 부모 UUID (이 선택의 공유 핸들)
          isOwner = true
          {
            const rec = uploadTrackRef.current
            if (rec && rec.pick === myPick) rec.jobId = upJobId
            else uploadTrackRef.current = { pick: myPick, jobId: upJobId }
          }
          setViewJob(m, { stage: 'uploading', jobId: upJobId, uploadPct: 100, startedAt })
          updateViewJob(m, (j) => (j.stage === 'uploading' ? { ...j, stage: 'extracting' } : j))
        }
        // 업로드 등록됐으면 가드 키는 여기서 푼다 — 이후 중복 시작은 같은 업로드를 빌려
        // 따라가거나 서버 재사용으로 수렴하므로, 실행 끝까지 들고 있을 이유가 없다.
        // (끝까지 들고 있으면 다음 시작이 수 분간 막혀 "늦게 붙는" 것처럼 보인다)
        activeRuns.current.delete(runKey)
        // 부모를 만든 실행만 실시간 진행을 그린다. 빌린 쪽은 대기 화면을 유지한다 (동일 화면 오염 방지).
        const linked = await waitForJobLink(upJobId, waitMs(legacyWaitMs(timeoutS, 10)), !isOwner ? undefined : (cur) => {
          if (!owned(m, request) || !cur.progress) return
          const p = cur.progress
          updateViewJob(m, (jj) => (jj.stage === 'extracting'
            ? { ...jj, jobId: upJobId, progress: { page: p.page ?? 0, pages: p.pages ?? 0, step: p.step ?? 'extracting' } } : jj))
        })
        if (linked.document_id == null) {
          return   // 연결 없이 끝남 (waitForJobLink 는 실패·타임아웃이면 throw 하므로 여기는 오지 않음)
        }
        const linkedId: number = linked.document_id
        docId = linkedId
        if (!owned(m, request) || filePickSeq.current !== myPick) {
          // 화면 주인은 떠났지만 작업은 보장한다 — 같은 문서·방식이면 서버가 이어쓰므로 중복 등록 없음.
          // (화면은 건드리지 않는다 — 지금 주인의 화면을 덮지 않게)
          void ensureSummary(linkedId, m)
          return
        }
        // 서버 미리보기 귀속만 ID로 확정한다 (file 은 로컬 선택본 그대로 — 서버 바이트를 넣지 않음)
        setSlotPreview((cur) => ({ ...cur, [m]: { ...cur[m], docId: linkedId } }))
        // 연결된 순간부터는 서버 확정 시각으로 경과를 잰다 (부모를 만든 쪽만 작업 ID를 슬롯에 둔다)
        updateViewJob(m, (j) => (isOwner && j.stage === 'extracting' && j.docId === undefined
          ? { ...j, jobId: upJobId, startedAt: serverMs(linked) ?? j.startedAt } : j))
        if (isHwp(srcFile) || isOffice(srcFile)) {           // 변환 PDF 로 미리보기 교체 (실패해도 요약은 계속)
          const reqSnap = request
          api.original(docId, srcFile.name).then(
            (original) => {
              // 늦게 도착한 예전 문서의 변환본이 지금 화면을 덮지 않게 (다른 파일 열기·새 실행은 request 를 올린다)
              if (!owned(m, reqSnap)) return
              setPreviewOf(m, { docId: linkedId, converted: original, serverFile: null })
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
      // 부모를 만들다 실패했으면(등록 전) 기록을 비운다 — 다음 시작이 새 부모를 만든다
      if (uploadTrackRef.current?.pick === myPick && !uploadTrackRef.current.jobId) {
        uploadTrackRef.current = null
      }
      // 실패는 이 슬롯에만 그린다 (다른 슬롯은 건드리지 않음)
      setViewJob(m, { stage: 'error', docId, error })
    }
    } finally {
      activeRuns.current.delete(runKey)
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
    clearStaged()
    setSharedFile(null)
    setModeLoading(false)
    setPreviewRequestOf('default', { status: 'idle' })
    setPreviewRequestOf('sections', { status: 'idle' })
    clearBlockLink()
    setSlotFile({ default: null, sections: null }); slotFileRef.current = { default: null, sections: null }; setSlotPreview(blankSlotPreviewMap()); setFileError(null)
    setViews({ default: idleView(), sections: idleView() })
  }

  /** 문서 목록에서 열기: 진행중 작업이면 그 UI를 이어보고, 아니면 저장된 결과를 불러온다. */
  const openSaved = async (id: number, name: string, mode?: SummaryMode | null) => {
    // (예전엔 '같은 이름의 파일을 올리는 중' 이면 저장된 결과 대신 진행 화면을 보였다 — 이름만 같은 예전 문서도 납치돼서 제거.
    //  올리는 중인 새 문서는 아직 문서 번호가 없어 목록에서는 작업 행(onOpenJob)으로만 열린다)
    // 소켓에 잡힌 진행중 작업이면 즉시 이어보기. 저장된 결과 행(mode 있음)을 눌렀는데
    // 그 방식의 진행중 작업이 없으면 저장된 결과를 보여준다 (다른 방식 진행중으로 납치 금지).
    // 느슨한 연결: 다른 슬롯은 건드리지 않는다 — 늦은 응답은 방식별 주인 검사(owned)가 거른다.
    const m = mode ?? summaryMode
    if (mode) setSummaryMode(mode)
    let slot = m
    let guard = claim(m)   // 화면 슬롯이 바뀌면 주인 토큰도 함께 옮긴다
    setModeLoading(false)
    // 진행중이면 서버 확정 작업(UUID)을 따라간다 (스냅샷 추측이 아니라 서버 조회 한 번으로).
    // 방식을 지정해 열었으면(목록의 행) 그 방식의 진행중만 따라간다 — 같은 문서의 다른 방식이
    // 나란히 돌 때 엉뚱한 쪽 화면으로 납치돼 두 슬롯이 같은 화면을 보여주는 오염 방지.
    try {
      const active = await api.activeJob(id, mode ?? null)
      if (active && owned(slot, guard)) {
        if (mode != null && active.mode !== mode) {
          /* 이 방식의 진행중이 아님 — 아래에서 저장된 결과 경로로 계속 */
        } else {
          setSummaryMode(active.mode ?? m)
          void followJob(active, true)
          return
        }
      }
    } catch { /* 조회 실패는 저장 결과 경로로 계속 */ }
    setView(m, { job: { stage: 'loading' }, result: null })   // 결과 탭은 유지
    setSlotFileOf(slot, null)
    clearPreviewOf(slot)
    setPreviewRequestOf(slot, { status: 'loading' })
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
      // 원본 미리보기 (HWP·Office 는 백엔드가 변환 PDF 를 준다). 실패해도 결과는 보임.
      // 서버 바이트는 file 에 넣지 않는다 — file 은 사용자가 고른 로컬 파일 전용 (이 슬롯에만 귀속)
      clearPreviewOf(slot)
      const office = isHwp({ name }) || isOffice({ name })
      try {
        const original = await api.original(id, name)
        if (!owned(slot, guard)) return
        setPreviewOf(slot, office
          ? { docId: detail.document_id ?? id, converted: original, serverFile: null }
          : { docId: detail.document_id ?? id, converted: null, serverFile: original })
        setPreviewRequestOf(slot, { status: 'idle' })
      } catch (e) {
        if (!owned(slot, guard)) return
        const error = toApiError(e)
        setPreviewRequestOf(slot, { status: 'error', message: error.code === 'HTTP_404' || error.code === 'NOT_FOUND'
          ? '원본 파일을 찾을 수 없습니다' : '원본 파일을 불러오지 못했습니다. 잠시 후 다시 열어 주세요.' })
      }
    } catch (e) {
      if (!owned(slot, guard)) return
      setPreviewRequestOf(slot, { status: 'idle' })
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
    // 2. 문서 찾기: 그 방식 화면의 docId → 따라가던 작업(UUID) → 저장 결과.
    // 다른 방식 슬롯의 문서는 빌려오지 않는다 (완전 분리). 빌린 문서 ID로 시작을 누르면
    // 고른 파일이 아닌 엉뚱한 문서를 요약해 버린다. 없으면 빈 화면 + 공유 선택 파일로 둔다.
    // 따라가던 작업은 WS 스냅샷 아니라도 HTTP 로 직접 확인한다 — 스냅샷이 비면(WS 끊김)
    // 예전 저장 결과가 이겨서 맨 처음 문서가 보이는 현상 방지.
    // 토글 전 보고 있던 슬롯의 부모를 우선한다 (같은 부모의 다른 방식 — 알약 진입 후 토글해도 남의 문서가 뜨지 않게).
    // 단, 대상 슬롯이 진행중·로딩·오류면 그 화면을 유지한다 (살아있는 진행을 토글이 지우지 않음).
    const srcView = views[summaryMode]
    const srcJob = srcView.job
    const srcTrackedDoc = ('jobId' in srcJob && srcJob.jobId)
      ? liveJobs.find((x) => x.job_id === srcJob.jobId)?.document_id ?? undefined
      : undefined
    const srcDocId = ('docId' in srcJob ? srcJob.docId : undefined)
      ?? srcTrackedDoc ?? srcView.result?.document_id ?? undefined
    const vDocId = 'docId' in v.job ? v.job.docId : undefined
    const followedDocId = curId
      ? (liveJobs.find((x) => x.job_id === curId)?.document_id
        ?? (await api.job(curId).catch(() => null))?.document_id)
      : undefined
    const dstTrackedId = ('jobId' in v.job && v.job.jobId) ? v.job.jobId : undefined
    const dstTrackedLive = dstTrackedId ? liveJobs.find((x) => x.job_id === dstTrackedId) : undefined
    // 대상이 따라가던 작업이 서버에서 이미 끝났으면(스냅샷 done/failed/소멸) 진행중이 아니다 —
    // WS가 끊긴 사이 묵은 stage에 갇혀 토글이 남의 문서를 붙잡지 않게. 스냅샷에 아직 없으면(방금 등록) 진행중으로 본다.
    const dstBusy = (v.job.stage === 'uploading' || v.job.stage === 'extracting' || v.job.stage === 'summarizing'
      || v.job.stage === 'loading' || v.job.stage === 'error')
      && (dstTrackedLive ? isPillJob(dstTrackedLive) : true)
    const docId = toggleDocId({
      srcDocId, dstBusy, dstDocId: vDocId, dstTrackedDocId: followedDocId, dstResultDocId: v.result?.document_id,
    })
      if (docId == null) {
        // 문서 확정 전(업로드·추출중): 이동은 보기만 한다. 등록은 시작 버튼 몫 — 토글이 대기열을 만들지 않는다.
        // 진행·오류 화면은 건드리지 않는다. 불러오기(loading)는 유지하지 않는다 —
        // 불러오던 실행이 죽으면 로딩 화면으로 굳는데, 놔두면 시작 화면으로 돌아간다.
        if (v.job.stage === 'error') return
        // 작업 UUID 확정 전(전송중)에는 화면 유지 (지우면 시작화면으로 꺼지고 시작 버튼도 없어진다).
        if ((v.job.stage === 'uploading' || v.job.stage === 'extracting' || v.job.stage === 'summarizing')
          && !('jobId' in v.job && v.job.jobId)) return
        // 이 슬롯이 따라가던 작업(UUID)이 있으면 보기만 따라간다 (등록 금지 — 내용으로 찾지 않음).
        // 스냅샷에 없어도 HTTP 로 직접 확인한다 — WS가 비면 자식 상태(작업중·대기·결과)를 놓치고
        // 멈춘 화면이 그대로 남는다. 끝난 자식은 문서가 연결되어 있으니 열어주고,
        // 실패·소멸한 자식은 오류 화면으로 (조용히 멈추지 않음).
        if (curId) {
          const snapUnlinked = liveJobs.find(
            (x) => x.job_id === curId && x.document_id == null && x.mode === m && isPillJob(x))
          const tracked = snapUnlinked ?? (await api.job(curId).catch(() => null))
          if (tracked && tracked.mode === m && (tracked.status === 'uploading'
            || tracked.status === 'extracting' || tracked.status === 'waiting')) {
            void followUploading(tracked); return
          }
          if (tracked && tracked.document_id != null) {
            void openSaved(tracked.document_id, tracked.file_name, tracked.mode ?? m); return
          }
          if (tracked && (tracked.status === 'failed' || tracked.error)) {
            const error = toApiError({ response: { data: { error: tracked.error ?? undefined }, status: 502 } }, 'MSG-04')
            setViewJob(m, { stage: 'error', error })
            return
          }
        }
        // 진행중 표시가 있으면 토글이 지우지 않는다 — 스냅샷·서버가 못 잡는 찰나에 빈 화면으로 덮으면
        // 따라가던 run 의 마무리가 주인 상실로 버려져 영원히 빈 화면이 된다.
        // run 자신의 기한(서버 기한+여유)이 끝나면 에러 화면으로 바뀌므로 여기서 덮을 필요가 없다.
        if (v.job.stage === 'uploading' || v.job.stage === 'extracting' || v.job.stage === 'summarizing') return
        // 진짜로 아무것도 없음 → 그 방식의 시작 안내 빈 화면으로 (탭 분리감).
        // 이탈 표시(주인 교체)를 해야 나중에 끝나도 여기로 끌려오지 않고 토스트만 뜬다.
        claim(m)
        clearBlockLink()
        setView(m, { result: null, job: { stage: 'awaiting', mode: m } })   // 결과 탭은 유지
        return
      }
      // 3. 서버 기준으로 진행중 확인 (슬롯 저장분 신뢰 금지 — 문서 ID + 그 방식 슬롯의 방식으로 새로 조회).
      // 부모 UUID(문서) + 방식 기준으로 자식 상태를 가져온다. 서버가 "없다"고 답하면
      // 스냅샷이 "있다"고 우겨도 믿지 않는다 (WS 끊김 때 끝난 작업 화면으로 굳는 것 방지).
      // 서버 조회 자체가 실패했을 때만 스냅샷으로 보완한다.
      const request = claim(m)
      setModeLoading(true)
      let serverFailed = false
      const serverActive = await api.activeJob(docId, m).catch(() => { serverFailed = true; return null })
      if (!owned(m, request)) return
      // 어느 쪽도 "이 슬롯의 작업 UUID"만 본다 (남의 방식 끌고 오기 금지).
      const snapLive = curId ? liveJobs.find((x) => x.job_id === curId) : undefined
      const snapOk = snapLive != null && snapLive.mode === m
        && (snapLive.document_id == null || snapLive.document_id === docId)
        && (snapLive.status === 'extracting' || snapLive.status === 'queued' || snapLive.status === 'running')
      const live = (serverActive && serverActive.mode === m
          && (serverActive.status === 'extracting' || serverActive.status === 'queued' || serverActive.status === 'running'))
        ? serverActive
        : (serverFailed && snapOk ? snapLive : undefined)
      if (live) {
        if (curId !== live.job_id) void followJob(live, true)
        else if (owned(m, request)) setModeLoading(false)   // 이미 그 작업을 보고 있음
        return
      }
      const extracting = curId ? liveJobs.find((x) => x.job_id === curId && x.mode === m
        && (x.status === 'uploading' || x.status === 'extracting')) : undefined
      if (extracting) { void followJob(extracting, true); return }
      // 4. 저장된 결과가 있으면 새로 보여준다 (캐시 표시 금지 — 항상 조회)
      try {
        const detail = await api.detail(docId, m)
        if (!owned(m, request)) return
        // 저장된 결과가 그 방식일 때만 보여준다 (detail 은 없으면 가장 최근 결과를 돌려주므로 모드 확인 필수)
        if (detail.summary?.mode === m) {
          clearBlockLink()
          ensureConverted(detail, m, () => owned(m, request))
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
    // 느슨한 연결: 지운 문서를 보여주던 슬롯의 늦은 응답만 무효화한다 (다른 슬롯 진행은 유지)
    // 지운 문서의 슬롯 미리보기를 해제 — 이름이 같은 다른 문서에 덧씌워지지 않게.
    // file 은 사용자가 고른 로컬 파일 전용이라 서버 바이트가 섞일 수 없어 건드리지 않는다.
    setSlotPreview((cur) => {
      let changed = false
      const next = { ...cur }
      for (const mm of ['default', 'sections'] as SummaryMode[]) {
        if (next[mm].docId === id) { next[mm] = blankSlotPreview(); changed = true }
      }
      return changed ? next : cur
    })
    ;(['default', 'sections'] as SummaryMode[]).forEach((mm) => {
      const w = views[mm]
      const wdoc = w.result?.document_id ?? ('docId' in w.job ? w.job.docId : undefined)
      if (wdoc !== id) return
      claim(mm)   // 지운 문서를 보여주던 슬롯의 늦은 응답만 무효화 (진행중이던 다른 슬롯은 유지)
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

  // 따라가는 작업이면 그 작업의 파일명을, 아니면 고른 파일·저장 결과를 쓴다 (표시·판정 모두 원본 기준)
  const trackedJobId = 'jobId' in job && job.jobId ? job.jobId : undefined
  const trackedJob = trackedJobId ? liveJobs.find((j) => j.job_id === trackedJobId) : undefined
  // 따라가는 작업이면 그 작업의 파일명을, 아니면 고른 파일·저장 결과를 쓴다 (표시·판정 모두 원본 기준)
  const processingName = trackedJob?.file_name ?? sf?.name ?? result?.file_name ?? undefined
  // 판정·표시는 원본 기준: 서버 미리보기가 들고 있는 원본 파일명도 쓴다 (저장 문서 열람 시 슬롯 파일은 비어 있음)
  const kindName = trackedJob?.file_name ?? sf?.name ?? sp.serverFile?.name ?? sp.converted?.name ?? ''
  // 지금 슬롯의 미리보기만 그린다 (다른 슬롯 문서는 섞지 않음). 서버 바이트는 업로드 경로에 쓰지 않는다.
  const previewFile = resolvePreviewFile(sp, sf)
  // PDF 는 미리보기에서 쪽수를 알 수 있으므로 상한을 넘으면 올리기 전에 알린다 (HWP 는 변환 후 서버가 알림)
  const maxPages = cfg?.max_pages ?? 300
  // 지금 슬롯의 미리보기 정보만 쓴다 — 전역이면 다른 슬롯 파일의 쪽수·종류가 섞인다
  const slotPreviewPages = previewInfo[summaryMode].pages
  const slotPreviewNeedsOcr = previewInfo[summaryMode].needsOcr
  const pageLimitError = (sf ?? sp.serverFile) && !sp.converted && slotPreviewPages > maxPages
    ? `문서가 너무 깁니다 (${slotPreviewPages}쪽). ${maxPages}쪽 이하 문서만 처리할 수 있습니다.` : null
  const shownFileError = fileError ?? pageLimitError
  const extractKind: ExtractKind = isHwp({ name: kindName }) ? 'hwp' : isOffice({ name: kindName }) ? 'office' : slotPreviewNeedsOcr ? 'ocr' : 'text'

  // 결과가 나온 뒤에도 요약 방식을 바꾸면 같은 문서를 그 방식으로 다시 요약할 수 있다 (업로드 없이 IF-02 만)
  const doneMode = result?.summary?.mode ?? 'default'
  const modeChanged = job.stage === 'done' && summaryMode !== doneMode
  const linkedDoc = job.stage === 'done' ? result : null
  const savedLoading = job.stage === 'loading'
  const docId = 'docId' in job ? job.docId : undefined
  // 처리 중에도 추가 등록 가능 (서버 FIFO 대기열). busy 는 버튼 잠금이 아니라 안내 문구에만 쓴다
  const canSubmit = !modeLoading && !savedLoading && (!!sf || docId !== undefined) && !shownFileError && (job.stage !== 'done' || modeChanged)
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
        if (seenFinished.current.size > POLICY.seenCap) seenFinished.current.clear()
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
          setTimeout(() => setToast(null), POLICY.toastMs)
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
    if (!due || Date.now() - lastListRefresh.current < POLICY.listRefreshCooldownMs) return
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
  const tailDraft = useJobDraft(job.stage === 'summarizing' ? job.jobId : undefined, waitMs(legacyWaitMs(timeoutS, 10)))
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
    setPreviewRequestOf(m, { status: 'idle' })
    // 들고 있던 파일(아직 시작 안 한 선택)은 알약으로 엿봐도 유지한다 — 파일 칩·시작하기가 살아 있음.
    // 이전에 연 저장 문서의 잔상(서버 원본)은 비운다 — 남은 미리보기가 따라보는 작업 것처럼 보이지 않게.
    // UUID 통일: 파일 객체 동일성으로만 유지한다 (내용·이름으로 추측 금지). 슬롯별로 판정한다.
    const kept = (slotFileRef.current[m] != null && slotFileRef.current[m] === slotFile[m]) ? slotFile[m] : null
    if (!owned(m, request)) return
    setSlotFileOf(m, kept)
    clearPreviewOf(m)   // 문서 미연결: 아직 어느 문서 바이트인지 확정 불가 — 이름으로 추측 금지
    const t0 = serverMs(target) ?? Date.now()
    setViewJob(m, { stage: 'extracting', jobId: target.job_id, uploadPct: 100, startedAt: t0 })
    try {
      const linked = await waitForJobLink(target.job_id, waitMs(legacyWaitMs(timeoutS, 10)), (cur) => {
        if (!owned(m, request) || !cur.progress) return
        const p = cur.progress
        updateViewJob(m, (jj) => (jj.stage === 'extracting'
          ? { ...jj, progress: { page: p.page ?? 0, pages: p.pages ?? 0, step: p.step ?? 'extracting' } } : jj))
      })
      if (!owned(m, request)) return
      if (linked.document_id == null) return
      // 따라보던 작업의 방식으로 연다 — 모드를 비우면 같은 문서의 다른 방식 진행중에
      // 납치돼 두 슬롯이 같은 화면을 보여줄 수 있다
      openSaved(linked.document_id, linked.file_name, target.mode ?? null)
    } catch (e) {
      if (!owned(m, request)) return
      const error = toApiError(e, 'MSG-04')
      if (error.code === 'TIMEOUT') void api.cancelJob(target.job_id).catch(() => {})
      setViewJob(m, { stage: 'error', error })
    }
  }
  /** 알약 진입 시 같은 부모(문서)의 다른 방식 상태를 옆 슬롯에 채운다.
   *  비어 있는 슬롯에만 — 진행중·고른 파일·결과·다른 문서는 손대지 않는다 (오염 방지).
   *  토글(왔다갔다)할 때 옆 화면이 비어 엇갈려 보이는 것을 막는다. */
  const syncSiblingFromParent = async (docId: number, followedMode: SummaryMode) => {
    const o: SummaryMode = followedMode === 'default' ? 'sections' : 'default'
    const ov = views[o]
    const oDoc = ('docId' in ov.job ? ov.job.docId : undefined) ?? ov.result?.document_id ?? null
    if (!siblingSyncAllowed(
      { stage: ov.job.stage, docId: oDoc, hasResult: ov.result != null, hasPick: slotFile[o] != null },
      docId,
    )) return
    const request = claim(o)
    try {
      // 진행중 자식이 있으면 따라간다 (대기·작업중 그대로)
      const active = await api.activeJob(docId, o).catch(() => null)
      if (!owned(o, request)) return
      if (active && active.mode === o && isFollowableJob(active)) { void followJob(active, true); return }
      // 저장된 결과가 있으면 보여준다 — 없으면 그대로 둔다 (빈 화면으로 덮지 않음)
      const detail = await api.detail(docId, o).catch(() => null)
      if (!owned(o, request) || !detail) return
      if (detail.summary?.mode === o) {
        clearBlockLink()
        ensureConverted(detail, o, () => owned(o, request))
        setView(o, { result: detail, job: { stage: 'done', docId } })
      }
    } catch { /* 조용히 둔다 — 클릭한 작업 따라가기에는 영향 없음 */ }
  }
  /** 알약에서 고른 그 작업을 그대로 따라간다 (같은 문서의 다른 방식과 섞지 않음).
   *  문서 미연결(업로드·추출중)이면 서버 진행률을 따라가다 연결되면 그 문서를 연다. */
  const openJob = (j: JobInfo | null) => {
    // 알약 탐색은 작업 UUID를 그대로 따라간다 (내용으로 찾지 않음).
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
    // 클릭한 작업은 자기 슬롯에, 같은 부모의 다른 자식(대기·작업·결과)은 옆 슬롯에 — 비어 있을 때만
    if (isFollowableJob(j)) { void followJob(j, true); void syncSiblingFromParent(j.document_id, j.mode ?? summaryMode); return }
    void openSaved(j.document_id, j.file_name, j.mode ?? null)
  }
  const blockedReason = savedLoading || modeLoading ? '문서를 불러오는 중입니다'
    : job.stage === 'done' && !modeChanged ? "이미 이 방식으로 요약했습니다. 요약 방식을 바꾸거나 '새 문서 요약'으로 새로 시작하세요"
    : !sf && docId === undefined ? '파일을 먼저 선택하세요' : shownFileError ? '선택한 파일을 사용할 수 없습니다' : null

  return (
    <div className="app">
      <Header tab={tab} onTab={setTab} onHome={goHome} fakeMode={cfg?.ai.mode === 'fake'}
        jobPill={pillJobs.length > 0
          ? <JobPill jobs={pillJobs} totalActive={shownTotal} connected={jobsConnected} focusJobId={trackedJobId} onOpen={openJob} orderJobs={liveActive} onDismiss={dismissPillJob} />
          : undefined}
        homeTitle={busy ? '처음 화면으로 (진행 중인 작업은 계속됩니다)' : '처음 화면으로'}
        center={tab === 'upload' && showWorkspace ? (
          <CompactBar
            file={sf} fileName={processingName} accept={allowed.join(',')}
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
            file={sf} fileName={processingName} fileError={shownFileError} accept={allowed} maxMb={maxMb}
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
              <PdfPreview key={`${sp.docId ?? 'local'}:${previewFile ? `${previewFile.name}:${previewFile.size}:${previewFile.lastModified}` : 'none'}`}
                request={previewRequest[summaryMode]} file={previewFile}
                onInfo={sp.converted ? undefined : (info) => setPreviewInfoOf(summaryMode, info)}
                convertedPreview={sp.converted != null && previewFile === sp.converted}
                // 결과가 화면에 있을 때만 블록을 원문과 잇는다 (다시 요약하는 중에는 눌러도 갈 곳이 없음)
                onBlockHover={linkedDoc ? (block) => setHoveredBlock(block ? blockId(linkedDoc.document_id, block) : null) : undefined}
                onBlockClick={linkedDoc ? (block) => {
                  setBlockNavigation({ id: blockId(linkedDoc.document_id, block) })
                  setView(summaryMode, { resultTab: 'keywords' })
                } : undefined}
                overlayPages={result && previewFile && sp.docId != null && sp.docId === result.document_id ? result.pages : null} />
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
                  {sf ? `${MODE_LABEL[job.mode]} 요약을 시작하려면 시작하기를 누르세요.`
                    : '파일을 선택하고 시작하기를 누르면 여기에 결과가 나옵니다.'}
                </div>
              )}
              {(job.stage === 'uploading' || job.stage === 'extracting' || job.stage === 'summarizing') && (
                <Processing stage={job.stage} uploadPct={job.uploadPct} extractKind={extractKind} startedAt={liveStartedAt ?? job.startedAt}
                  progress={summaryProgress ?? job.progress} draft={summaryDraft} summaryMode={summaryMode}
                  jobNote={activeWaitingNote != null ? '' : jobNote} waitingNote={activeWaitingNote} fileName={processingName} />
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
