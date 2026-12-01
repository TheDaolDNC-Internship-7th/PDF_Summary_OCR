import { describe, expect, it } from 'vitest'
import { progressView } from './Processing'

describe('progressView', () => {
  it('변환 단계는 파일 종류별 문구', () => {
    expect(progressView({ page: 0, pages: 0, step: 'convert' }, 'hwp').text).toBe('한글(HWP) 문서 변환 중…')
    expect(progressView({ page: 0, pages: 0, step: 'convert' }, 'office').text).toBe('Office 문서 변환 중…')
  })

  it('쪽·그림 진행 표시', () => {
    expect(progressView({ page: 3, pages: 10, step: 'ocr' }, 'ocr').text).toBe('글자 인식(OCR) 중… 쪽 3/10')
    expect(progressView({ page: 2, pages: 5, step: 'figures' }, 'ocr').text).toBe('그림·표 읽는 중… 그림 2/5')
  })
})
