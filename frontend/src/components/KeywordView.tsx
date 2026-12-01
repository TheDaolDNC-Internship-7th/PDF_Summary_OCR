// SCR-04 키워드 분류 결과: 분류별 색 칩 · 범례 · 원문/요약문 하이라이트 · 칩 필터 · 번호 → 원문 위치 이동 (FR-05, FR-08)
import { useEffect, useMemo, useRef, useState } from 'react'
import type { DocumentDetail } from '../api/types'
import { blockId, blockLabel } from '../lib/blocks'
import { categoryColors, firstOccurrences } from '../lib/keywords'
import { splitTableSegments, type MdSeg } from '../lib/markdown'
import { Highlighted } from './Highlighted'

/** 원문 패널(box) 안에서 target 이 위쪽 1/3 지점에 오도록 부드럽게 스크롤 */
function scrollIntoPane(box: HTMLElement, target: HTMLElement) {
  const top = target.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop
  box.scrollTo({ top: Math.max(0, top - box.clientHeight / 3), behavior: 'smooth' })
}

export function KeywordView({ doc, activeBlock, blockNavigation, onNavigated }: {
  doc: DocumentDetail
  activeBlock?: string | null
  /** PDF 블록 클릭으로 들어온 이동 요청 — 한 번 스크롤하면 onNavigated 로 비운다 (탭을 다시 열 때 또 이동하지 않게) */
  blockNavigation?: { id: string } | null
  onNavigated?: () => void
}) {
  const [selected, setSelected] = useState<number | null>(null)
  // 키워드가 많거나 폭이 좁으면 두 줄까지만 보이고 '모두 보기'로 펼친다 (원문·요약문이 밀려 내려가지 않게)
  const chipsRef = useRef<HTMLDivElement>(null)
  const [chipsOpen, setChipsOpen] = useState(false)
  const [chipsOverflow, setChipsOverflow] = useState(false)
  useEffect(() => {
    const el = chipsRef.current
    if (!el) return
    const measure = () => setChipsOverflow(el.scrollHeight > el.clientHeight + 2 || (chipsOpen && el.scrollHeight > 80))
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    measure()
    return () => ro.disconnect()
  }, [chipsOpen, doc.keywords])
  const original = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const box = original.current
    if (!box || !blockNavigation) return
    const target = box.querySelector<HTMLElement>(`[data-block-id="${CSS.escape(blockNavigation.id)}"]`)
    if (target) scrollIntoPane(box, target)
    onNavigated?.()
  }, [blockNavigation, onNavigated])
  const colors = useMemo(() => categoryColors(doc.keywords), [doc.keywords])
  const s = doc.summary!

  const byCategory = useMemo(() => {
    const m = new Map<string, number[]>()
    doc.keywords.forEach((k, i) => m.set(k.category, [...(m.get(k.category) ?? []), i]))
    return m
  }, [doc.keywords])

  // 번호 클릭 → 원문 패널에서 키워드가 처음 나온 곳(없으면 등장 페이지)으로 스크롤하고 잠깐 강조
  const [flash, setFlash] = useState<{ kw: number; page: number | null } | null>(null)
  const jump = (kw: number) => {
    const box = original.current
    const mark = document.getElementById(`orig-kw-${kw}`)
    const target = mark ?? document.getElementById(`orig-page-${doc.keywords[kw].pages[0]}`)
    if (!box || !target) return
    scrollIntoPane(box, target)
    setSelected(kw)
    setFlash({ kw, page: mark ? null : doc.keywords[kw].pages[0] ?? null })
    setTimeout(() => setFlash(null), 1400)
  }

  const marker = (kw: number) => (
    <button className="kw-no" onClick={() => jump(kw)} title="원문의 해당 위치로 이동">{kw + 1}</button>
  )
  // 원문(페이지 순)과 요약문(개요 → 핵심 내용 → 결론 순)에서 각 키워드가 처음 나오는 조각
  // 원문 표시 단위: 쪽 → 블록(제목·본문·표·그림) → 글 조각·표 칸. 키워드 첫 위치는 이 표시 순서대로 계산한다
  // (블록이 없는 쪽 = 빈 쪽·v0.13 이전 문서는 쪽 텍스트 한 덩어리)
  type Cell = { text: string; firsts: Set<number> }
  type SegView = { kind: 'text'; text: string; firsts: Set<number> } | { kind: 'table'; head: Cell[]; rows: Cell[][] }
  const orig = useMemo((): { type: string; rescued: boolean; segs: SegView[] }[][] => {
    const pages = doc.pages.map((p) => {
      const blocks = p.blocks?.length ? p.blocks : [{ type: '', text: p.text, bbox: null, rescued: false }]
      return blocks.map((b) => ({ type: b.type, rescued: b.rescued === true, segs: b.text ? splitTableSegments(b.text) : [] as MdSeg[] }))
    })
    const units: string[] = []
    for (const pg of pages) for (const b of pg) for (const sg of b.segs) {
      if (sg.kind === 'text') units.push(sg.text)
      else units.push(...sg.head, ...sg.rows.flat())
    }
    const all = firstOccurrences(units, doc.keywords)
    let k = 0
    const take = (): Set<number> => all[k++]
    return pages.map((pg) => pg.map((b) => ({
      type: b.type,
      rescued: b.rescued,
      segs: b.segs.map((sg): SegView => sg.kind === 'text'
        ? { ...sg, firsts: take() }
        : { ...sg, head: sg.head.map((text) => ({ text, firsts: take() })), rows: sg.rows.map((r) => r.map((text) => ({ text, firsts: take() }))) }),
    })))
  }, [doc])
  const sumTexts = [s.overview, ...s.key_points.flatMap((p) => [p.title, p.description]), s.conclusion]
  const sumFirsts = firstOccurrences(sumTexts, doc.keywords)
  const kp = (i: number, part: 0 | 1) => sumFirsts[1 + i * 2 + part]

  return (
    <div className="keywords">
      <div className="chip-bar">
        <div className={`chips${chipsOpen ? ' open' : ''}`} ref={chipsRef}>
          {[...byCategory.entries()].map(([cat, idxs]) => idxs.map((i) => {
            const c = colors.get(cat)!
            const k = doc.keywords[i]
            return (
              <button
                key={i}
                className={`chip${selected === i ? ' on' : ''}${selected !== null && selected !== i ? ' dim' : ''}`}
                style={{ background: c.bg, color: c.fg, borderColor: c.fg }}
                onClick={() => setSelected(selected === i ? null : i)}
                title={`${cat} · ${k.pages.length ? `p.${k.pages.join(', ')}` : '원문에서 정확히 일치하는 표현 없음'}\n클릭하면 이 키워드만 강조, 다시 누르면 전체`}
              >
                <span className="chip-no">{i + 1}</span>{k.word}
              </button>
            )
          }))}
        </div>
        {(chipsOverflow || chipsOpen) && (
          <button type="button" className="chips-toggle" onClick={() => setChipsOpen(!chipsOpen)}>
            {chipsOpen ? '접기 ▴' : `키워드 ${doc.keywords.length}개 모두 보기 ▾`}
          </button>
        )}
        <div className="legend">
          {[...colors.entries()].map(([cat, c]) => (
            <span key={cat}><i style={{ background: c.bg, borderColor: c.fg }} />{cat}</span>
          ))}
        </div>
      </div>

      <div className="two-col">
        <div className="pane">
          <div className="pane-title">원문</div>
          <div className="pane-body" ref={original}>
            {doc.pages.map((p, pi) => (
              <section key={p.page_no} id={`orig-page-${p.page_no}`} className={`page-text${flash?.page === p.page_no ? ' flash' : ''}`}>
                <div className="page-label">p.{p.page_no}{p.source === 'ocr' && <span className="badge">OCR</span>}</div>
                {orig[pi].map((b, bi) => {
                  const id = blockId(doc.document_id, { page: p.page_no, index: bi })
                  return (
                  <div key={bi} data-block-id={id} className={`${b.type ? `ocr-block ocr-${b.type.toLowerCase()}` : 'pre'}${activeBlock === id ? ' block-linked' : ''}`}>
                    {b.type && <span className="badge block-type">{blockLabel(b.type)}</span>}
                    {b.rescued && <span className="badge rescued" title="그림 읽기 모델(Surya)이 그래프·표에서 읽은 내용 — 수치는 원본과 확인하세요">그림 판독</span>}
                    {b.segs.length === 0 && b.type ? (
                      <span className="muted small">(글자를 읽지 못한 {blockLabel(b.type)} 영역)</span>
                    ) : b.segs.map((sg, si) => {
                      const hl = (text: string, firsts: Set<number>, key: string | number) => (
                        <Highlighted key={key} text={text} keywords={doc.keywords} colors={colors} selected={selected}
                          firstId={(kw) => `orig-kw-${kw}`} firsts={firsts} flash={flash?.page === null ? flash.kw : null} />
                      )
                      return sg.kind === 'text' ? hl(sg.text, sg.firsts, si) : (
                        <div key={si} className="md-table-wrap">
                          <table className="md-table">
                            <thead><tr>{sg.head.map((c, ci) => <th key={ci}>{hl(c.text, c.firsts, ci)}</th>)}</tr></thead>
                            <tbody>{sg.rows.map((r, ri) => (
                              <tr key={ri}>{r.map((c, ci) => <td key={ci}>{hl(c.text, c.firsts, ci)}</td>)}</tr>
                            ))}</tbody>
                          </table>
                        </div>
                      )
                    })}
                  </div>
                  )
                })}
              </section>
            ))}
          </div>
        </div>
        <div className="pane">
          <div className="pane-title">요약문</div>
          <div className="pane-body">
            <h4>개요</h4>
            <p><Highlighted text={s.overview} keywords={doc.keywords} colors={colors} selected={selected} afterFirst={marker} firsts={sumFirsts[0]} /></p>
            <h4>핵심 내용</h4>
            <ol className="points">
              {s.key_points.map((p, i) => (
                <li key={i}>
                  <strong><Highlighted text={p.title} keywords={doc.keywords} colors={colors} selected={selected} afterFirst={marker} firsts={kp(i, 0)} /></strong>
                  {' — '}
                  <Highlighted text={p.description} keywords={doc.keywords} colors={colors} selected={selected} afterFirst={marker} firsts={kp(i, 1)} />
                </li>
              ))}
            </ol>
            <h4>결론</h4>
            <p><Highlighted text={s.conclusion} keywords={doc.keywords} colors={colors} selected={selected} afterFirst={marker} firsts={sumFirsts[sumFirsts.length - 1]} /></p>
            <div className="muted small">번호를 누르면 원문의 해당 위치로 이동합니다.</div>
          </div>
        </div>
      </div>
    </div>
  )
}
