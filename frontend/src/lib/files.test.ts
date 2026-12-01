import { describe, expect, it } from 'vitest'
import { checkFile, formatSize, isHwp, isOffice, pdfName } from './files'

const f = (name: string, size: number) => ({ name, size }) as File
const EXTS = ['.pdf', '.png', '.jpg']

describe('checkFile', () => {
  it('허용 형식·크기 통과', () => expect(checkFile(f('a.PDF', 1000), EXTS, 20)).toBeNull())
  it('형식 오류 → MSG-01', () => expect(checkFile(f('a.docx', 1000), EXTS, 20)).toContain('PDF·이미지·HWP'))
  it('한글 파일 판별·이름', () => {
    expect(isHwp(f('보고서.HWPX', 1))).toBe(true)
    expect(isHwp(f('보고서.pdf', 1))).toBe(false)
    expect(pdfName('회의록.v2.hwp')).toBe('회의록.v2.pdf')
  })
  it('Office 파일 판별', () => {
    expect(isOffice(f('보고서.DOCX', 1))).toBe(true)
    expect(isOffice(f('결산.xls', 1))).toBe(true)
    expect(isOffice(f('보고서.hwp', 1))).toBe(false)
  })
  it('크기 초과 → MSG-02', () => expect(checkFile(f('a.pdf', 21 * 1024 * 1024), EXTS, 20)).toContain('20MB'))
  it('크기 표기', () => expect(formatSize(2.3 * 1024 * 1024)).toBe('2.3MB'))
})
