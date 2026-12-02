import { describe, expect, it } from 'vitest'
import { deleteConfirm } from './messages'

describe('deleteConfirm (v0.22 요약 결과 삭제 확인)', () => {
  it('같은 업로드에 다른 결과가 남으면 무엇이 남는지와 파일 유지를 안내', () => {
    const m = deleteConfirm('보고서.pdf', 'sections', '12-02 14:31', ['default', 'sections'])
    expect(m).toContain("'보고서.pdf' (12-02 14:31 업로드) 의 구간별 요약 결과")
    expect(m).toContain("이 업로드에 '기본' 결과가 남으므로")
    expect(m).not.toContain('함께 지워집니다')
  })
  it('그 업로드의 마지막 결과면 파일까지 지워지고, 같은 이름의 다른 업로드는 영향 없음', () => {
    const m = deleteConfirm('보고서.pdf', 'default', '12-02 09:10', ['default'])
    expect(m).toContain('업로드한 파일(변환 PDF 포함)')
    expect(m).toContain('같은 이름의 다른 업로드에는 영향이 없습니다')
  })
  it('요약 전 문서', () => {
    expect(deleteConfirm('보고서.pdf', null, '12-02 09:10', [])).toContain('(요약 전)')
  })
})
