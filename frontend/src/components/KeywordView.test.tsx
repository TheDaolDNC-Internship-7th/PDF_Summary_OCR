import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { DocumentDetail, PageText } from '../api/types'
import { KeywordView } from './KeywordView'

function render(pages: PageText[]) {
  const doc: DocumentDetail = {
    document_id: 1, file_name: 'table.pdf', file_size: 1, file_type: 'pdf', page_count: pages.length,
    ocr_used: false, ocr_model: null, created_at: '', text: '', pages,
    summary: { overview: '', key_points: [], conclusion: '' },
    keywords: [{ word: 'alpha\nbeta', category: 'test', pages: [1] }], llm: null, llm_model: null,
  }
  return renderToStaticMarkup(<KeywordView doc={doc} />)
}

describe('merged original view', () => {
  it('keeps block labels, rescued figures, empty cells and exactly one keyword target', () => {
    const text = '|Name||\n|---|---|\n|alpha<br>beta|a\\|b|'
    const html = render([{ page_no: 1, source: 'text_layer', text, blocks: [
      { type: 'table', text, bbox: [0, 0, 100, 100] },
      { type: 'image', text: 'alpha\nbeta', bbox: null, rescued: true },
    ] }])
    expect(html).toContain('그림 판독')
    expect(html).toContain('ocr-table')
    expect(html).toContain('<th scope="col"><span></span></th>')
    expect(html).toContain('a|b')
    expect(html).not.toContain('&lt;br&gt;')
    expect(html.match(/id="orig-kw-0"/g)).toHaveLength(1)
    expect(html).toContain('tabindex="0" role="region"')
  })
  it('renders stored pages without blocks as accessible tables too', () => {
    const html = render([{ page_no: 1, source: 'ocr', text: '|A|B|\n|---|---|\n|alpha<br>beta|2|' }])
    expect(html).toContain('class="extracted-table"')
    expect(html.match(/id="orig-kw-0"/g)).toHaveLength(1)
  })
})
