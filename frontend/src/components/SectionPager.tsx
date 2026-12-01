// 구간별 요약 (요약 방식 '구간별'): 한 번에 한 구간씩, 1·2·3… 번호로 넘겨 본다
import { useState } from 'react'
import type { Keyword, SummarySection } from '../api/types'
import { Highlighted } from './Highlighted'

export const pageRange = (a: number, b: number) => (a === b ? `p.${a}` : `p.${a}~${b}`)

export function SectionPager({ sections, keywords }: { sections: SummarySection[]; keywords: Keyword[] }) {
  const [at, setAt] = useState(0)
  const i = Math.min(at, sections.length - 1)
  const sec = sections[i]
  return (
    <div className="section-pager">
      <nav className="section-nav" aria-label="구간 이동">
        <button type="button" className="btn sm" disabled={i === 0} onClick={() => setAt(i - 1)} aria-label="이전 구간">‹</button>
        {sections.map((s, k) => (
          <button key={k} type="button" className={`section-no${k === i ? ' active' : ''}`} aria-current={k === i ? 'page' : undefined}
            title={`${s.title} (${pageRange(s.page_from, s.page_to)})`} onClick={() => setAt(k)}>
            {k + 1}
          </button>
        ))}
        <button type="button" className="btn sm" disabled={i === sections.length - 1} onClick={() => setAt(i + 1)} aria-label="다음 구간">›</button>
        <span className="muted small section-count">{i + 1} / {sections.length} 구간</span>
      </nav>
      <article className="section-card" aria-live="polite">
        <div className="section-head">
          <span className="section-badge">{i + 1}</span>
          <strong className="section-title">{sec.title}</strong>
          <span className="section-pages">{pageRange(sec.page_from, sec.page_to)}</span>
        </div>
        <p><Highlighted text={sec.summary} keywords={keywords} mode="bold" /></p>
        {sec.key_points.length > 0 && (
          <ul>{sec.key_points.map((x, k) => <li key={k}><Highlighted text={x} keywords={keywords} mode="bold" /></li>)}</ul>
        )}
      </article>
    </div>
  )
}
