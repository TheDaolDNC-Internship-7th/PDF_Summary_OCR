import { describe, expect, it } from 'vitest'
import { blockLabel } from './blocks'

describe('blockLabel', () => {
  it('주요 종류를 한국어로 바꾼다', () => {
    expect(blockLabel('table')).toBe('표')
    expect(blockLabel('figure')).toBe('그림')
    expect(blockLabel('title')).toBe('제목')
    expect(blockLabel('text')).toBe('본문')
    expect(blockLabel('chart')).toBe('차트')
  })
  it('대소문자를 무시하고 모르는 종류는 그대로 둔다', () => {
    expect(blockLabel('Table')).toBe('표')
    expect(blockLabel('footnote')).toBe('footnote')
  })
})
