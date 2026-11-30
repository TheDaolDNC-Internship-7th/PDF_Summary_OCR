import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { createElement } from 'react'
import { parseExtractedText } from './extractedText'
import { ExtractedText } from '../components/ExtractedText'

describe('추출 원문 표', () => {
  it('본문과 여러 표의 순서, 빈 셀, 이스케이프 파이프와 줄바꿈을 보존한다', () => {
    const blocks = parseExtractedText('앞\n|열1|열2|\n|---|---|\n|가\\|나<br>다||\n사이\n|다른 표|\n|---|\n|끝|\n뒤')
    expect(blocks).toEqual([
      { type: 'text', text: '앞' },
      { type: 'table', rows: [['열1', '열2'], ['가|나\n다', '']] },
      { type: 'text', text: '사이' },
      { type: 'table', rows: [['다른 표'], ['끝']] },
      { type: 'text', text: '뒤' },
    ])
  })

  it('표가 아닌 원문과 잘못된 행을 삭제하지 않는다', () => {
    const text = '일반 본문\n|표 아님|\n\n공백 보존'
    expect(parseExtractedText(text)).toEqual([{ type: 'text', text }])
    expect(parseExtractedText('|A|B|\n|---|---|\n|잘못된 행|')[1]).toEqual({ type: 'text', text: '|잘못된 행|' })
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
})
