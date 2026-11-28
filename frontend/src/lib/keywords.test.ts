import { describe, expect, it } from 'vitest'
import type { Keyword } from '../api/types'
import { categoryColors, firstOccurrences, segment } from './keywords'

const kw = (word: string, category = '주제'): Keyword => ({ word, category, pages: [] })

describe('segment', () => {
  it('키워드 구간을 나눈다 (대소문자·공백 차이 허용)', () => {
    const s = segment('평생 교육법과 OCR 기술', [kw('평생교육법'), kw('ocr')])
    expect(s).toEqual([
      { text: '평생 교육법', kw: 0 }, { text: '과 ', kw: null }, { text: 'OCR', kw: 1 }, { text: ' 기술', kw: null },
    ])
  })
  it('긴 키워드를 먼저 맞춘다', () => {
    const s = segment('진로교육센터', [kw('진로'), kw('진로교육센터')])
    expect(s).toEqual([{ text: '진로교육센터', kw: 1 }])
  })
  it('정규식 특수문자를 안전하게 처리', () => {
    expect(segment('C++ (언어)', [kw('C++'), kw('(언어)')]).map((x) => x.kw)).toEqual([0, null, 1])
  })
  it('키워드가 없으면 원문 그대로', () => {
    expect(segment('텍스트', [])).toEqual([{ text: '텍스트', kw: null }])
  })
})

describe('categoryColors', () => {
  it('분류마다 다른 색, 같은 분류는 같은 색', () => {
    const m = categoryColors([kw('a', '법령'), kw('b', '교육'), kw('c', '법령')])
    expect(m.size).toBe(2)
    expect(m.get('법령')).not.toEqual(m.get('교육'))
  })
})

describe('firstOccurrences', () => {
  it('키워드마다 처음 나온 조각에만 표시, 다시 계산해도 같은 결과', () => {
    const texts = ['문서 검색', '검색 요약', '문서']
    const k = [kw('문서'), kw('검색'), kw('요약')]
    const a = firstOccurrences(texts, k)
    expect(a.map((s) => [...s].sort())).toEqual([[0, 1], [2], []])
    expect(firstOccurrences(texts, k)).toEqual(a)
  })
})
