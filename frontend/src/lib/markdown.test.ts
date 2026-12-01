import { describe, expect, it } from 'vitest'
import { splitTableSegments } from './markdown'

describe('splitTableSegments', () => {
  it('표 없는 텍스트는 그대로 둔다', () => {
    expect(splitTableSegments('그냥 본문\n두 줄')).toEqual([{ kind: 'text', text: '그냥 본문\n두 줄' }])
  })
  it('마크다운 표를 분리한다', () => {
    const segs = splitTableSegments('앞말\n| a | b |\n|---|---|\n| 1 | 2 |\n뒷말')
    expect(segs).toEqual([
      { kind: 'text', text: '앞말' },
      { kind: 'table', head: ['a', 'b'], rows: [['1', '2']] },
      { kind: 'text', text: '뒷말' },
    ])
  })
  it('이스케이프된 파이프를 셀로 살린다', () => {
    const segs = splitTableSegments('| a\\|b | c |\n|---|---|\n| 1 | 2 |')
    expect(segs).toEqual([{ kind: 'table', head: ['a|b', 'c'], rows: [['1', '2']] }])
  })
  it('구분선 없는 파이프 줄은 표로 보지 않는다', () => {
    const t = '작성: 김지훈 | 결재: 박서연'
    expect(splitTableSegments(t)).toEqual([{ kind: 'text', text: t }])
  })
})
