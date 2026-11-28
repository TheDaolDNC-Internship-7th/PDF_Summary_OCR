import { describe, expect, it } from 'vitest'
import { checkFile, formatSize } from './files'

const f = (name: string, size: number) => ({ name, size }) as File
const EXTS = ['.pdf', '.png', '.jpg']

describe('checkFile', () => {
  it('허용 형식·크기 통과', () => expect(checkFile(f('a.PDF', 1000), EXTS, 20)).toBeNull())
  it('형식 오류 → MSG-01', () => expect(checkFile(f('a.hwp', 1000), EXTS, 20)).toContain('PDF 또는 이미지'))
  it('크기 초과 → MSG-02', () => expect(checkFile(f('a.pdf', 21 * 1024 * 1024), EXTS, 20)).toContain('20MB'))
  it('크기 표기', () => expect(formatSize(2.3 * 1024 * 1024)).toBe('2.3MB'))
})
