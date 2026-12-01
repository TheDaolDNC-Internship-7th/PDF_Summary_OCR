import { describe, expect, it } from 'vitest'
import { newStreamState, pushText } from './progress'

describe('pushText', () => {
  it('누적 텍스트에서 새 완성 줄만 파싱한다', () => {
    const st = newStreamState()
    expect(pushText(st, '{"page":1')).toEqual([])
    const evs = pushText(st, '{"page":1,"pages":2,"step":"ocr"}\n{"page":2')
    expect(evs).toEqual([{ page: 1, pages: 2, step: 'ocr' }])
    expect(pushText(st, '{"page":1,"pages":2,"step":"ocr"}\n{"page":2,"pages":2}\n')).toEqual([
      { page: 2, pages: 2 },
    ])
  })

  it('깨진 줄은 버리고 다음 줄을 살린다', () => {
    const st = newStreamState()
    expect(pushText(st, 'not json\n{"done":true}\n')).toEqual([{ done: true }])
  })
})
