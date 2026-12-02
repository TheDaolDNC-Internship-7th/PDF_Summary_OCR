import { describe, expect, it } from 'vitest'
import { partialSummary } from './draft'

describe('partialSummary', () => {
  it('닫히지 않은 개요도 지금까지 온 만큼 보여 준다', () => {
    expect(partialSummary('{"overview": "PostgreSQL 16 으로 결정')).toEqual({ overview: 'PostgreSQL 16 으로 결정', points: [] })
  })

  it('문서 구조 표시는 지운다', () => {
    expect(partialSummary('{"overview": "[제목] 설계서 [본문] 내용').overview).toBe('설계서 내용')
  })

  it('주요 내용은 제목·설명 순서대로, 이스케이프를 푼다', () => {
    const raw = '{"overview": "개요 \\"인용\\"", "key_points": [{"title": "DB", "description": "pgvector 사용"}, {"title": "제한", "descr'
    expect(partialSummary(raw)).toEqual({
      overview: '개요 "인용"',
      points: [{ title: 'DB', description: 'pgvector 사용' }, { title: '제한', description: '' }],
    })
  })
})
