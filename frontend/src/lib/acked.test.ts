import { describe, expect, it } from 'vitest'
import { loadAcked, saveAcked } from './acked'

function mem(): Pick<Storage, 'getItem' | 'setItem'> & { dump: () => string | null } {
  let v: string | null = null
  return {
    getItem: () => v,
    setItem: (_k: string, nv: string) => { v = nv },
    dump: () => v,
  }
}

describe('acked (실패 알림 읽음 표시)', () => {
  it('저장·불러오기 round-trip', () => {
    const s = mem()
    saveAcked(new Set(['a', 'b']), s)
    expect(loadAcked(s)).toEqual(new Set(['a', 'b']))
  })

  it('깨진 값·없는 값은 빈 집합', () => {
    const s = mem()
    expect(loadAcked(s)).toEqual(new Set())
    expect(loadAcked({ getItem: () => '{oops', setItem: () => {} })).toEqual(new Set())
    expect(loadAcked({ getItem: () => '42', setItem: () => {} })).toEqual(new Set())
    expect(loadAcked(null)).toEqual(new Set())
  })

  it('200개까지만 유지', () => {
    const s = mem()
    saveAcked(new Set(Array.from({ length: 250 }, (_, i) => `j${i}`)), s)
    const loaded = loadAcked(s)
    expect(loaded.size).toBe(200)
    expect(loaded.has('j0')).toBe(false)
    expect(loaded.has('j249')).toBe(true)
  })
})
