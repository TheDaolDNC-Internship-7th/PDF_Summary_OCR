// 문서 목록 검색 아일랜드: 헤더 중앙에 들어가는 검색어 | 검색 방식 | 검색 버튼
import { SEARCH_MODE_OPTIONS, type SearchMode } from '../lib/seg'
import { SegToggle } from './SegToggle'

interface Props {
  q: string
  mode: SearchMode
  loading: boolean
  onQ: (q: string) => void
  onMode: (m: SearchMode) => void
  onSubmit: () => void
}

export function SearchIsland({ q, mode, loading, onQ, onMode, onSubmit }: Props) {
  const similarBlocked = mode === 'similar' && !q.trim()
  return (
    <form className="search-island" onSubmit={(e) => { e.preventDefault(); if (!similarBlocked) onSubmit() }}>
      <input
        className="search-input"
        value={q}
        onChange={(e) => onQ(e.target.value)}
        placeholder={mode === 'keyword' ? '문서명 또는 키워드 입력 (비우면 전체)' : '찾고 싶은 내용을 문장으로 입력'}
        aria-label="문서 검색어"
      />
      <SegToggle options={SEARCH_MODE_OPTIONS} value={mode} onChange={(v) => onMode(v as SearchMode)} />
      <button className="btn primary island-btn" disabled={loading || similarBlocked}
        title={similarBlocked ? '유사 문서 검색은 문장을 입력해야 합니다' : undefined}>검색</button>
    </form>
  )
}
