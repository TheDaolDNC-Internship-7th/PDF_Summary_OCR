// 슬롯별 미리보기 해소 규칙 (크로스 문서·변환 혼입 회귀).
// 재현: 기본 슬롯에 문서A·구간별 슬롯에 문서B를 열로 토글하면 결과A+미리보기B가 떴다.
import { describe, expect, it } from 'vitest'
import {
  blankSlotPreview, blankSlotPreviewMap, isBlankSlotPreview,
  previewMatchesDoc, resolvePreviewFile, type SlotPreview,
} from './preview'

const f = (name: string) => new File(['x'], name)

describe('resolvePreviewFile (슬롯 안에서만 해소)', () => {
  it('변환본 > 서버 원본 > 고른 파일 순', () => {
    const local = f('local.pdf')
    expect(resolvePreviewFile(blankSlotPreview(), local)).toBe(local)
    expect(resolvePreviewFile({ docId: 1, converted: null, serverFile: f('a.pdf') }, local)?.name).toBe('a.pdf')
    const p: SlotPreview = { docId: 2, converted: f('b.pdf'), serverFile: f('a.pdf') }
    expect(resolvePreviewFile(p, local)?.name).toBe('b.pdf')
  })

  it('아무것도 없으면 null', () => {
    expect(resolvePreviewFile(blankSlotPreview(), null)).toBeNull()
  })

  it('크로스 문서: 각 슬롯은 자기 문서 바이트만 내놓는다', () => {
    // 기본=A(pdf 원본), 구간별=B(hwp 변환본). 토글해도 서로 섞이지 않는다.
    const map = blankSlotPreviewMap()
    map.default = { docId: 1, converted: null, serverFile: f('a.pdf') }
    map.sections = { docId: 2, converted: f('b.pdf'), serverFile: null }
    expect(resolvePreviewFile(map.default, f('other.pdf'))?.name).toBe('a.pdf')
    expect(resolvePreviewFile(map.sections, f('other.pdf'))?.name).toBe('b.pdf')
    expect(previewMatchesDoc(map.default, 1)).toBe(true)
    expect(previewMatchesDoc(map.default, 2)).toBe(false)
    expect(previewMatchesDoc(map.sections, 2)).toBe(true)
  })

  it('변환 혼입: 변환본이 있으면 서버 원본·로컬 파일이 미리보기를 덮지 않는다', () => {
    const p: SlotPreview = { docId: 7, converted: f('doc.pdf'), serverFile: null }
    expect(resolvePreviewFile(p, f('upload.pdf'))?.name).toBe('doc.pdf')
    expect(isBlankSlotPreview(p)).toBe(false)
    expect(isBlankSlotPreview(blankSlotPreview())).toBe(true)
  })
})
