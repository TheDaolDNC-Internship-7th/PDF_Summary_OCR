import { describe, expect, it } from 'vitest'
import type { ListRow } from './list'
import { allRowKeys, isAllSelected, pickRows, toggleKey } from './selection'

const row = (over: Partial<ListRow> = {}): ListRow => ({
  document_id: 1, file_name: 'r.pdf', created_at: '2026-01-01',
  keywords: [], mode: 'default', ...over,
})

describe('selection (선택 삭제용 키 집합)', () => {
  it('토글은 불변으로 덧붙이고 뺀다', () => {
    const a = new Set<string>()
    const b = toggleKey(a, '1:default')
    expect(a.has('1:default')).toBe(false)
    expect(b.has('1:default')).toBe(true)
    expect(toggleKey(b, '1:default').has('1:default')).toBe(false)
  })

  it('키·추림·전체선택', () => {
    const rows = [row({ document_id: 1, mode: 'default' }), row({ document_id: 1, mode: 'sections' })]
    expect(allRowKeys(rows)).toEqual(['1:default', '1:sections'])
    expect(allRowKeys(null)).toEqual([])
    const sel = new Set(['1:default'])
    expect(pickRows(rows, sel)).toHaveLength(1)
    expect(isAllSelected(rows, sel)).toBe(false)
    expect(isAllSelected(rows, new Set(['1:default', '1:sections']))).toBe(true)
    expect(isAllSelected([], sel)).toBe(false)
  })
})
