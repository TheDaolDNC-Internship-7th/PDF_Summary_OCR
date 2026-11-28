// SCR-05 문서 목록·검색: 키워드 검색(IF-03) / 유사 문서 검색(IF-06), 10건 페이지, 빈 결과(MSG-06), 행 클릭 → 저장된 결과
import { useCallback, useEffect, useState } from 'react'
import { api, toApiError } from '../api/client'
import { MSG } from '../messages'

type Mode = 'keyword' | 'similar'
interface Row { document_id: number; file_name: string; created_at: string; keywords: string[]; score?: number }

export function DocumentList({ onOpen }: { onOpen: (id: number, name: string) => void }) {
  const [q, setQ] = useState('')
  const [mode, setMode] = useState<Mode>('keyword')
  const [rows, setRows] = useState<Row[] | null>(null)
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [size, setSize] = useState(10)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)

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
          <tr><th>문서명</th><th>업로드일</th><th>대표 키워드</th><th className="num">유사도</th></tr>
        </thead>
        <tbody>
          {rows?.map((r) => (
            <tr key={r.document_id} onClick={() => onOpen(r.document_id, r.file_name)} title="클릭하면 저장된 요약 결과를 엽니다">
              <td className="name">{r.file_name}</td>
              <td>{r.created_at.slice(0, 10)}</td>
              <td className="muted">{r.keywords.slice(0, 3).join(' · ') || '-'}</td>
              <td className="num">{r.score === undefined ? '—' : r.score.toFixed(2)}</td>
            </tr>
          ))}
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
