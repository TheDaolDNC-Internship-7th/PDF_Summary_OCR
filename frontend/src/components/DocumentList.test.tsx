import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { DocumentList } from './DocumentList'
import type { ListRow } from '../lib/list'

const row = (over: Partial<ListRow> = {}): ListRow => ({
  document_id: 1, file_name: 'r.pdf', created_at: '2026-01-01',
  keywords: [], mode: 'default', ...over,
})

const base = {
  mode: 'keyword' as const, page: 1, pages: 1, total: 2, loading: false, error: null, note: null,
  deletingKey: null, onRemove: vi.fn(), reindexingId: null, onReindex: vi.fn(),
  onOpen: vi.fn(), onPage: vi.fn(), selectable: true, onToggle: vi.fn(),
  onToggleAll: vi.fn(), onClear: vi.fn(), bulkDeleting: false, onRemoveSelected: vi.fn(),
}

describe('DocumentList 선택 삭제', () => {
  it('선택된 행만 체크되고 벌크 바가 뜬다', () => {
    const html = renderToStaticMarkup(
      <DocumentList {...base} rows={[row({ document_id: 1 }), row({ document_id: 2 })]}
        selected={new Set(['1:default'])} />)
    expect(html).toContain('1건')
    expect(html).toContain('선택 삭제')
    // 체크된 박스 1개 (헤더 전체선택은 indeterminate라 checked 아님)
    expect((html.match(/checked=""/g) ?? []).length).toBe(1)
  })

  it('선택 없으면 벌크 바가 안 뜬다', () => {
    const html = renderToStaticMarkup(
      <DocumentList {...base} rows={[row()]} selected={new Set()} />)
    expect(html).not.toContain('선택 삭제')
  })

  it('유사 검색 모드에서는 체크박스가 없다', () => {
    const html = renderToStaticMarkup(
      <DocumentList {...base} mode="similar" rows={[row()]} selectable={false} selected={new Set()} />)
    expect(html).not.toContain('type="checkbox"')
  })
})
