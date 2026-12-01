import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { createElement } from 'react'
import { splitTableSegments, plainText } from './markdown'
import { ExtractedText } from '../components/ExtractedText'

describe('추출 원문 표', () => {
  it('main에서 지원하던 바깥 파이프 없는 표와 빈 원문도 유지한다', () => {
    expect(splitTableSegments('a | b\n---|---\n1 | 2')).toEqual([
      { kind: 'table', head: ['a', 'b'], rows: [['1', '2']] },
    ])
    expect(splitTableSegments('')).toEqual([{ kind: 'text', text: '' }])
  })

  it('공백 있는 Markdown 표와 이스케이프 파이프를 파싱한다', () => {
    expect(splitTableSegments('앞말\n| a\\|b | c |\n|---|---|\n| 1 | 2 |\n뒷말')).toEqual([
      { kind: 'text', text: '앞말' },
      { kind: 'table', head: ['a|b', 'c'], rows: [['1', '2']] },
      { kind: 'text', text: '뒷말' },
    ])
  })

  it('일반 본문과 구분선 없는 파이프 줄을 그대로 둔다', () => {
    for (const text of ['그냥 본문\n두 줄', '작성: 김지훈 | 결재: 박서연']) {
      expect(splitTableSegments(text)).toEqual([{ kind: 'text', text }])
    }
  })

  it('본문과 여러 표의 순서, 빈 셀, 이스케이프 파이프와 줄바꿈을 보존한다', () => {
    const blocks = splitTableSegments('앞\n|열1|열2|\n|---|---|\n|가\\|나<br>다||\n사이\n|다른 표|\n|---|\n|끝|\n뒤')
    expect(blocks).toEqual([
      { kind: 'text', text: '앞' },
      { kind: 'table', head: ['열1', '열2'], rows: [['가|나\n다', '']] },
      { kind: 'text', text: '사이' },
      { kind: 'table', head: ['다른 표'], rows: [['끝']] },
      { kind: 'text', text: '뒤' },
    ])
  })

  it('표가 아닌 원문과 잘못된 행을 삭제하지 않는다', () => {
    const text = '일반 본문\n|표 아님|\n\n공백 보존'
    expect(splitTableSegments(text)).toEqual([{ kind: 'text', text }])
    expect(splitTableSegments('|A|B|\n|---|---|\n|잘못된 행|')[1]).toEqual({ kind: 'text', text: '|잘못된 행|' })
  })

  it('HTML은 실행하지 않고 키워드 최초 위치 ID를 페이지당 한 번만 붙인다', () => {
    const html = renderToStaticMarkup(createElement(ExtractedText, {
      text: '키워드\n|제목|\n|---|\n|키워드<br/><img src=x onerror=alert(1)>|',
      keywords: [{ word: '키워드', category: '주제', pages: [1] }],
      firstId: (kw) => `orig-kw-${kw}`,
    }))
    expect(html).toContain('<table')
    expect(html).toContain('scope="col"')
    expect(html.match(/id="orig-kw-0"/g)).toHaveLength(1)
    expect(html).toContain('&lt;img')
    expect(html).not.toContain('<img')
    expect(html).not.toContain('&lt;br')
  })

  it('백엔드가 표 앞뒤에 둔 빈 줄은 걷어내고 본문 안의 빈 줄은 남긴다', () => {
    expect(splitTableSegments('첫 줄\n둘째 줄\n\n|A|B|\n|---|---|\n|1|2|\n\n뒤 문단\n\n끝')).toEqual([
      { kind: 'text', text: '첫 줄\n둘째 줄' },
      { kind: 'table', head: ['A', 'B'], rows: [['1', '2']] },
      { kind: 'text', text: '뒤 문단\n\n끝' },
    ])
  })

  it('백엔드가 이스케이프한 파이프와 빈 헤더 칸을 열 개수 그대로 해석한다', () => {
    expect(splitTableSegments('|Name||\n|---|---|\n|a\\|b|1|')).toEqual([
      { kind: 'table', head: ['Name', ''], rows: [['a|b', '1']] },
    ])
    expect(plainText('|평생<br>교육법|a\\|b|')).toBe('|평생\n교육법|a|b|')
  })

  it('표 번호는 표만 세고, <br>로 나뉜 셀의 키워드도 첫 위치 ID를 받는다', () => {
    const html = renderToStaticMarkup(createElement(ExtractedText, {
      text: '앞\n\n|A|\n|---|\n|1|\n\n사이\n\n|B|\n|---|\n|평생<br>교육법|',
      keywords: [{ word: '평생교육법', category: '주제', pages: [1] }],
      firstId: (kw) => `orig-kw-${kw}`,
      firsts: new Set([0]),
    }))
    expect(html).toContain('aria-label="원문 표 1"')
    expect(html).toContain('aria-label="원문 표 2"')
    expect(html).not.toContain('원문 표 3')
    expect(html.match(/aria-label=/g)).toHaveLength(2)
    expect(html.match(/id="orig-kw-0"/g)).toHaveLength(1)
  })
})
