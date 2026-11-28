// 키워드 분류 색 + 하이라이트 구간 계산 (SCR-03 · SCR-04 · SCR-05 에서 같은 색을 쓴다)
import type { Keyword } from '../api/types'

// 분류 색: 배경(하이라이트) / 글자(칩 테두리·범례). 분류가 더 많으면 반복.
export const PALETTE = [
  { bg: '#dbe7fb', fg: '#2f5fb3' },   // 파랑
  { bg: '#fde2d6', fg: '#c0582b' },   // 주황
  { bg: '#d5f1e4', fg: '#1f8a5b' },   // 초록
  { bg: '#ece0fa', fg: '#7646b5' },   // 보라
  { bg: '#fbf0c9', fg: '#9a7410' },   // 노랑
  { bg: '#f9d9e5', fg: '#b23c6a' },   // 분홍
]

/** 분류명 → 색 (처음 나온 순서대로 배정) */
export function categoryColors(keywords: Keyword[]): Map<string, (typeof PALETTE)[number]> {
  const m = new Map<string, (typeof PALETTE)[number]>()
  for (const k of keywords) {
    if (!m.has(k.category)) m.set(k.category, PALETTE[m.size % PALETTE.length])
  }
  return m
}

export interface Segment { text: string; kw: number | null }   // kw = keywords 배열 인덱스

function escape(ch: string): string {
  return ch.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** 키워드 하나를 공백 차이에 관대한 정규식 조각으로 ("평생교육법" ↔ "평생 교육법") */
function pattern(word: string): string {
  return [...word.replace(/\s+/g, '')].map(escape).join('\\s*')
}

/** text 를 키워드 등장 구간과 나머지로 자른다. 긴 키워드를 먼저 맞춘다. 대소문자 무시. */
export function segment(text: string, keywords: Keyword[]): Segment[] {
  const order = keywords.map((k, i) => ({ i, w: k.word.trim() })).filter((x) => x.w)
    .sort((a, b) => b.w.length - a.w.length)
  if (!text || !order.length) return [{ text, kw: null }]
  const re = new RegExp(order.map((x) => `(${pattern(x.w)})`).join('|'), 'gi')
  const out: Segment[] = []
  let last = 0
  for (const m of text.matchAll(re)) {
    if (!m[0]) continue
    const group = m.slice(1).findIndex((g) => g !== undefined)
    if (m.index > last) out.push({ text: text.slice(last, m.index), kw: null })
    out.push({ text: m[0], kw: order[group].i })
    last = m.index + m[0].length
  }
  if (last < text.length) out.push({ text: text.slice(last), kw: null })
  return out
}

/** 여러 텍스트 조각을 순서대로 볼 때, 각 키워드가 '처음' 나오는 조각 — 조각별 키워드 집합 (순수 함수) */
export function firstOccurrences(texts: string[], keywords: Keyword[]): Set<number>[] {
  const seen = new Set<number>()
  return texts.map((t) => {
    const here = new Set<number>()
    for (const s of segment(t, keywords)) {
      if (s.kw !== null && !seen.has(s.kw)) { seen.add(s.kw); here.add(s.kw) }
    }
    return here
  })
}
