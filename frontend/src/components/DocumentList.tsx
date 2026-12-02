// SCR-05 문서 목록·검색: 키워드 검색(IF-03) / 유사 문서 검색(IF-06), 10건 페이지, 빈 결과(MSG-06), 행 클릭 → 저장된 결과
// v0.22: 행 = 요약 결과(문서 × 요약 방식). 기본·구간별 결과가 따로 남고, 결과마다 삭제 (마지막 결과면 업로드 파일까지)
import { useCallback, useEffect, useState } from 'react'
import { api, toApiError } from '../api/client'
import type { SummaryMode } from '../api/types'
import { shortTime } from '../lib/format'
import { MODE_LABEL, MSG, deleteConfirm } from '../messages'

type Mode = 'keyword' | 'similar'
interface Row {
  document_id: number; file_name: string; created_at: string; keywords: string[]; score?: number
  mode?: SummaryMode | null; summarized_at?: string | null; result_count?: number; doc_modes?: SummaryMode[]
}

interface Props {
  onOpen: (id: number, name: string, mode?: SummaryMode | null) => void
  /** 삭제한 뒤 알림 — 지금 화면에 열린 결과였으면 App 이 화면을 정리한다 */
  onDeleted?: (id: number, mode: SummaryMode | null, documentDeleted: boolean) => void
}

export function DocumentList({ onOpen, onDeleted }: Props) {
  const [q, setQ] = useState('')
  const [mode, setMode] = useState<Mode>('keyword')
  const [rows, setRows] = useState<Row[] | null>(null)
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [size, setSize] = useState(10)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)       // 삭제 중인 행 key

  const search = useCallback(async (m: Mode, query: string, p: number) => {
    setLoading(true); setError(null); setNote(null)
    try {
      if (m === 'keyword') {
        const r = await api.list(query.trim(), p)
        setRows(r.items); setTotal(r.total); setSize(r.page_size); setPage(r.page)
      } else {
        const r = await api.similar(query.trim())
        setRows(r.items); setTotal(r.items.length); setPage(1)
        if (!r.indexed_documents) setNote('아직 유사 검색용 색인이 만들어진 문서가 없습니다. (요약을 마친 문서가 색인됩니다)')
      }
    } catch (e) {
      setError(toApiError(e).message); setRows([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { search('keyword', '', 1) }, [search])   // 화면에 들어오면 최신순 10건

  const remove = async (r: Row) => {
    const mode = r.mode ?? null
    if (!window.confirm(deleteConfirm(r.file_name, mode, shortTime(r.created_at), r.doc_modes ?? []))) return
    const key = rowKey(r)
    setDeleting(key); setError(null)
    try {
      const res = await api.remove(r.document_id, mode)
      onDeleted?.(r.document_id, mode, res.document_deleted)
      // 지금 쪽이 비면 앞 쪽으로 (행 1개 남은 상태에서 지운 경우)
      const lastOnPage = (rows?.length ?? 0) <= 1 && page > 1
      await search('keyword', q, lastOnPage ? page - 1 : page)
      setNote(res.document_deleted ? `'${r.file_name}' 을(를) 삭제했습니다 (업로드 파일 포함).`
        : `'${r.file_name}' 의 ${MODE_LABEL[mode!]} 요약 결과를 삭제했습니다.`)
    } catch (e) {
      setError(toApiError(e).message)
    } finally {
      setDeleting(null)
    }
  }

  const similarBlocked = mode === 'similar' && !q.trim()
  const pages = Math.max(1, Math.ceil(total / size))
  const window5 = Array.from({ length: pages }, (_, i) => i + 1).filter((n) => Math.abs(n - page) <= 2 || n === 1 || n === pages)

  return (
    <section className="card list-card">
      <form className="search-row" onSubmit={(e) => { e.preventDefault(); if (!similarBlocked) search(mode, q, 1) }}>
        <input
          className="search-input"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={mode === 'keyword' ? '문서명 또는 키워드 입력 (비우면 전체)' : '찾고 싶은 내용을 문장으로 입력'}
        />
        <fieldset className="mode">
          <label><input type="radio" checked={mode === 'keyword'} onChange={() => setMode('keyword')} />키워드 검색</label>
          <label><input type="radio" checked={mode === 'similar'} onChange={() => setMode('similar')} />유사 문서 검색</label>
        </fieldset>
        <button className="btn primary" disabled={loading || similarBlocked}
          title={similarBlocked ? '유사 문서 검색은 문장을 입력해야 합니다' : undefined}>검색</button>
      </form>

      <table className="doc-table">
        <thead>
          <tr>
            <th>문서명</th><th>요약 방식</th>
            <th title="같은 파일을 여러 번 올리면 업로드마다 따로 저장됩니다 — 업로드 시각으로 구분">업로드</th>
            <th>요약</th>
            <th>대표 키워드</th><th className="num">유사도</th>{mode === 'keyword' && <th className="act" />}
          </tr>
        </thead>
        <tbody>
          {rows?.map((r, i) => {
            // 바로 위 행과 같은 업로드(문서)의 다른 결과면 묶음 표시 — 같은 이름의 다른 업로드와 구분
            const sameUpload = mode === 'keyword' && i > 0 && rows[i - 1].document_id === r.document_id
            return (
            <tr key={rowKey(r)} className={sameUpload ? 'same-upload' : undefined}
              onClick={() => onOpen(r.document_id, r.file_name, r.mode)}
              title="클릭하면 저장된 요약 결과를 엽니다">
              <td className="name">{sameUpload
                ? <span className="muted" title="바로 위와 같은 업로드의 다른 요약 결과">└ 같은 업로드</span> : r.file_name}</td>
              <td>{r.mode ? <span className={`mode-tag ${r.mode}`}>{MODE_LABEL[r.mode]}</span>
                : mode === 'keyword' ? <span className="muted">요약 전</span> : <span className="muted">최근 결과</span>}</td>
              <td className="time">{shortTime(r.created_at)}</td>
              <td className="time">{r.summarized_at ? shortTime(r.summarized_at) : '-'}</td>
              <td className="muted">{r.keywords.slice(0, 3).join(' · ') || '-'}</td>
              <td className="num">{r.score === undefined ? '—' : r.score.toFixed(2)}</td>
              {mode === 'keyword' && (
                <td className="act">
                  <button type="button" className="btn sm danger" disabled={deleting !== null}
                    aria-label={`${r.file_name} ${r.mode ? MODE_LABEL[r.mode] + ' 요약 결과' : '문서'} 삭제`}
                    title={r.mode && (r.doc_modes?.length ?? 0) > 1 ? '이 요약 결과만 삭제' : '삭제 (업로드 파일·원문까지)'}
                    onClick={(e) => { e.stopPropagation(); remove(r) }}>
                    {deleting === rowKey(r) ? '삭제 중…' : '삭제'}
                  </button>
                </td>
              )}
            </tr>
            )
          })}
        </tbody>
      </table>
      {loading && <div className="muted center">불러오는 중…</div>}
      {!loading && rows?.length === 0 && !error && <div className="empty-box">{MSG['MSG-06']}</div>}
      {error && <div className="err center">{error}</div>}
      {note && <div className="muted small center">{note}</div>}

      {mode === 'keyword' && pages > 1 && (
        <div className="pagination">
          <button className="btn sm" disabled={page <= 1} onClick={() => search('keyword', q, page - 1)}>‹</button>
          {window5.map((n, i) => (
            <span key={n}>
              {i > 0 && n - window5[i - 1] > 1 && <span className="muted">…</span>}
              <button className={`btn sm${n === page ? ' current' : ''}`} onClick={() => search('keyword', q, n)}>{n}</button>
            </span>
          ))}
          <button className="btn sm" disabled={page >= pages} onClick={() => search('keyword', q, page + 1)}>›</button>
        </div>
      )}
    </section>
  )
}

const rowKey = (r: Row) => `${r.document_id}:${r.mode ?? '-'}`
