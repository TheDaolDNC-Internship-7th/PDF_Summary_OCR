// 화면 흐름 (화면 정의서 2장): SCR-01 업로드 → SCR-02 처리 중 → 성공: SCR-03/04 결과 · 실패: 오류 → 다시 시도
//                              SCR-05 문서 목록 → 저장된 결과 열기(다시 요약하지 않음)
import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, toApiError } from './api/client'
import type { ClientConfig, DocumentDetail, SummaryMode } from './api/types'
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

type Job =
  | { stage: 'idle'; docId?: number }                                     // docId: 목록에서 연 '요약 전' 문서
  | { stage: 'loading' }                                                 // 저장 문서 상세 조회 중에는 이전 문서 ID를 보유하지 않음
  | { stage: Stage; docId?: number; uploadPct: number; startedAt: number; progress?: ExtractProgress; draft?: string }
  | { stage: 'error'; docId?: number; error: ApiError }
  | { stage: 'done'; docId: number }

export default function App() {
  const [tab, setTab] = useState<Tab>('upload')
  const [cfg, setCfg] = useState<ClientConfig | null>(null)
  const [cfgError, setCfgError] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const [previewRequest, setPreviewRequest] = useState<{ status: 'idle' | 'loading' } | { status: 'error'; message: string }>({ status: 'idle' })
  const savedRequest = useRef(0)
  const [preview, setPreview] = useState({ pages: 1, needsOcr: false })
  const [converted, setConverted] = useState<File | null>(null)   // HWP 를 변환한 PDF (업로드 후 미리보기용)
  const [summaryMode, setSummaryMode] = useState<SummaryMode>('default')       // 요약 방식: 기본 / 구간별
  const [job, setJob] = useState<Job>({ stage: 'idle' })
  const [result, setResult] = useState<DocumentDetail | null>(null)
  const [modeLoading, setModeLoading] = useState(false)                       // 저장된 다른 방식 결과로 바꾸는 중
  const [resultTab, setResultTab] = useState<'summary' | 'keywords'>('summary')
  const [hoveredBlock, setHoveredBlock] = useState<string | null>(null)
  const [blockNavigation, setBlockNavigation] = useState<{ id: string } | null>(null)
  const [toast, setToast] = useState<string | null>(null)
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
  const [reindexingId, setReindexingId] = useState<number | null>(null)     // 목록에서 다시 색인 중인 문서 (v0.26)
  const clearBlockLink = () => { setBlockNavigation(null); setHoveredBlock(null) }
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

  const busy = job.stage === 'uploading' || job.stage === 'extracting' || job.stage === 'summarizing'
  const allowed = cfg?.allowed_exts ?? DEFAULT_EXTS
  const maxMb = cfg?.max_upload_mb ?? 20
  const timeoutS = cfg?.ai_timeout_s ?? 600

  const chooseFile = (f: File) => {
    // 고르는 즉시 형식·크기 검사 (MSG-01/02). HWP 는 서버에 변환기가 없으면 미리 막는다
    const err = checkFile(f, allowed, maxMb)
      ?? (isHwp(f) && cfg?.hwp?.available === false ? HWP_UNAVAILABLE : null)
      ?? (isOffice(f) && cfg?.office?.available === false ? OFFICE_UNAVAILABLE : null)
    clearBlockLink()
    savedRequest.current += 1
    setModeLoading(false)
    setPreviewRequest({ status: 'idle' })
    setFileError(err)
    setFile(err ? null : f)
    setConverted(null)
    setResult(null)
    setJob({ stage: 'idle' })
    setResultTab('summary')
  }

  /** 시작하기 / 다시 시도. summaryOnly: 업로드가 이미 끝났으면 IF-02 만 다시 */
  const run = async (summaryOnly: boolean) => {
    if (job.stage === 'loading') return
    let docId = summaryOnly ? job.docId : undefined
    const startedAt = Date.now()
    clearBlockLink()                                       // 같은 문서를 다시 요약해도 예전 블록 강조·이동이 남지 않게
    try {
      if (docId === undefined) {
        if (!file) return
        setJob({ stage: 'uploading', uploadPct: 0, startedAt })
        const up = await api.upload(file, {
          timeoutMs: (timeoutS * Math.max(1, preview.pages) + 60) * 1000,
          onProgress: (pct) => setJob((j) => (j.stage === 'uploading' ? { ...j, uploadPct: pct } : j)),
          onUploaded: () => setJob((j) => (j.stage === 'uploading' ? { ...j, stage: 'extracting' } : j)),
          onExtractProgress: (p) => setJob((j) => (j.stage === 'uploading' || j.stage === 'extracting'
            ? { ...j, stage: 'extracting', progress: p } : j)),
        })
        docId = up.document_id
        if (isHwp(file) || isOffice(file)) {                 // 변환 PDF 로 미리보기 교체 (실패해도 요약은 계속)
          api.original(up.document_id, pdfName(file.name)).then(setConverted).catch(() => undefined)
        }
      }
      const id = docId
      setJob({ stage: 'summarizing', docId: id, uploadPct: 100, startedAt })
      // 구간별은 구간마다 LLM 을 한 번 더 부르므로 (최대 8구간 + 전체) 제한 시간을 늘린다
      await api.summarize(id, { mode: summaryMode, timeoutMs: (timeoutS * (summaryMode === 'sections' ? 10 : 3) + 60) * 1000,
        // delta 는 생성 중인 최종 요약 조각 → 이어 붙임. 조각 없는 final 알림(시작·다시 시도)은 비움
        onProgress: (p) => setJob((j) => (j.stage !== 'summarizing' ? j
          : p.delta !== undefined ? { ...j, draft: (j.draft ?? '') + p.delta }
          : { ...j, progress: p, draft: p.step === 'final' ? '' : j.draft })) })
      const detail = await api.detail(id, summaryMode)
      setResult(detail)
      setResultTab('summary')
      setJob({ stage: 'done', docId: id })
      setToast(MSG['MSG-08'])
      setTimeout(() => setToast(null), 2500)
    } catch (e) {
      setJob({ stage: 'error', docId, error: toApiError(e, docId === undefined ? 'MSG-03' : 'MSG-04') })
    }
  }

  /** 제목 클릭 → 홈(요약하기 첫 화면). 처리 중이면 진행 상태를 잃지 않게 탭만 이동 */
  const goHome = () => {
    setTab('upload')
    if (!busy) reset()
  }

  const reset = () => {
    savedRequest.current += 1
    setModeLoading(false)
    setPreviewRequest({ status: 'idle' })
    clearBlockLink()
    setFile(null); setConverted(null); setFileError(null); setResult(null); setJob({ stage: 'idle' }); setResultTab('summary')
  }

  /** 문서 목록에서 열기: 저장된 결과를 불러온다 (다시 요약하지 않음). mode: 목록 행의 요약 방식 (없으면 가장 최근 결과) */
  const openSaved = async (id: number, name: string, mode?: SummaryMode | null) => {
    const request = ++savedRequest.current
    setModeLoading(false)
    setJob({ stage: 'loading' })
    setFile(null)
    setConverted(null)
    setResult(null)
    setPreviewRequest({ status: 'loading' })
    setTab('upload')
    clearBlockLink()
    setFileError(null)
    try {
      const detail = await api.detail(id, mode)
      if (request !== savedRequest.current) return
      setResult(detail.summary ? detail : null)
      if (detail.summary) setSummaryMode(detail.summary.mode ?? 'default')    // 저장된 결과의 요약 방식으로 맞춤
      setJob(detail.summary ? { stage: 'done', docId: id } : { stage: 'idle', docId: id })
      setResultTab('summary')
      // 원본 미리보기 (HWP·Office 는 백엔드가 변환 PDF 를 준다). 실패해도 결과는 보임
      setConverted(null)
      const office = isHwp({ name }) || isOffice({ name })
      try {
        const original = await api.original(id, office ? pdfName(name) : name)
        if (request !== savedRequest.current) return
        // 변환 PDF 를 converted 로도 둬야 블록 오버레이 조건(previewFile === converted)이 맞는다
        if (office) setConverted(original)
        setFile(original)
        setPreviewRequest({ status: 'idle' })
      } catch (e) {
        if (request !== savedRequest.current) return
        const error = toApiError(e)
        setPreviewRequest({ status: 'error', message: error.code === 'HTTP_404' || error.code === 'NOT_FOUND'
          ? '원본 파일을 찾을 수 없습니다' : '원본 파일을 불러오지 못했습니다. 잠시 후 다시 열어 주세요.' })
      }
    } catch (e) {
      if (request !== savedRequest.current) return
      setPreviewRequest({ status: 'idle' })
      setJob({ stage: 'error', error: toApiError(e) })
    }
  }

  /** 요약 방식 선택. 결과 화면에서 이 문서에 이미 저장된 방식으로 바꾸면 그 결과를 바로 보여 준다 (다시 요약하지 않음) */
  const chooseSummaryMode = async (m: SummaryMode) => {
    setSummaryMode(m)
    if (job.stage !== 'done' || !result || result.summary?.mode === m || !result.modes?.includes(m)) return
    const request = ++savedRequest.current
    const id = result.document_id
    setModeLoading(true)
    try {
      const detail = await api.detail(id, m)
      if (request !== savedRequest.current) return
      clearBlockLink()
      setResult(detail)
    } catch (e) {
      if (request !== savedRequest.current) return
      setToast(toApiError(e).message)
      setTimeout(() => setToast(null), 2500)
    } finally {
      if (request === savedRequest.current) setModeLoading(false)
    }
  }

  /** 목록에서 결과를 지웠을 때: 지금 열린 결과(또는 문서 전체)였으면 첫 화면으로, 다른 방식만 지웠으면 저장 목록만 갱신 */
  const onDeleted = (id: number, mode: SummaryMode | null, documentDeleted: boolean) => {
    const shownId = result?.document_id ?? ('docId' in job ? job.docId : undefined)
    if (shownId !== id) return
    if (documentDeleted || !result || result.summary?.mode === mode) reset()
    else setResult({ ...result, modes: (result.modes ?? []).filter((x) => x !== mode) })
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
  const canSubmit = !modeLoading && !savedLoading && !busy && (!!file || docId !== undefined) && !shownFileError && (job.stage !== 'done' || modeChanged)
  // 진입점 정리: 시작 전(파일만 고른 상태 포함)에는 미리보기·결과 칸을 숨긴다.
  // 처리 중·불러오기·오류·저장 문서·결과가 있을 때만 보여준다.
  const showWorkspace = !!result || busy || job.stage === 'loading' || job.stage === 'error'
    || (job.stage === 'idle' && job.docId !== undefined)
  const blockedReason = savedLoading || modeLoading ? '문서를 불러오는 중입니다' : busy ? '처리 중입니다'
    : job.stage === 'done' && !modeChanged ? "이미 이 방식으로 요약했습니다. 요약 방식을 바꾸거나 '새 문서 요약'으로 새로 시작하세요"
    : !file && docId === undefined ? '파일을 먼저 선택하세요' : shownFileError ? '선택한 파일을 사용할 수 없습니다' : null

  return (
    <div className="app">
      <Header tab={tab} onTab={setTab} onHome={goHome} fakeMode={cfg?.ai.mode === 'fake'}
        homeTitle={busy ? '처리 중에는 요약하기 화면으로 이동만 합니다' : '처음 화면으로'}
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
      {toast && <div className="toast">{toast}</div>}
      <ModelPanel cfg={cfg} onRefresh={loadConfig} />

      {tab === 'list' ? (
        <DocumentList
          rows={listRows} mode={listMode} page={listPage} pages={listPages} total={listTotal}
          loading={listLoading} error={listError} note={listNote}
          deletingKey={deletingKey} onRemove={removeListRow}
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
              <PdfPreview key={previewFile ? `${previewFile.name}:${previewFile.size}:${previewFile.lastModified}` : 'none'}
                request={previewRequest} file={previewFile} onInfo={converted ? undefined : setPreview}
                // 결과가 화면에 있을 때만 블록을 원문과 잇는다 (다시 요약하는 중에는 눌러도 갈 곳이 없음)
                onBlockHover={linkedDoc ? (block) => setHoveredBlock(block ? blockId(linkedDoc.document_id, block) : null) : undefined}
                onBlockClick={linkedDoc ? (block) => {
                  setBlockNavigation({ id: blockId(linkedDoc.document_id, block) })
                  setResultTab('keywords')
                } : undefined}
                overlayPages={result && previewFile && (previewFile.name === result.file_name || previewFile === converted) ? result.pages : null} />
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
              {(job.stage === 'uploading' || job.stage === 'extracting' || job.stage === 'summarizing') && (
                <Processing stage={job.stage} uploadPct={job.uploadPct} extractKind={extractKind} startedAt={job.startedAt}
                  progress={job.progress} draft={job.draft} summaryMode={summaryMode} />
              )}
              {job.stage === 'error' && <ErrorState error={job.error} onRetry={() => run(job.docId !== undefined)} />}
              {job.stage === 'done' && result && (
                <>
                  <div className="result-tabs">
                    <button className={resultTab === 'summary' ? 'active' : ''} onClick={() => setResultTab('summary')}>요약</button>
                    <button className={resultTab === 'keywords' ? 'active' : ''} onClick={() => setResultTab('keywords')}>키워드</button>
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
