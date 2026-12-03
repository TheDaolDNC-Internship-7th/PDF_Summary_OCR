import { describe, expect, it } from 'vitest'
import { progressView, summaryLabel } from './Processing'

describe('progressView', () => {
  it('변환 단계는 파일 종류별 문구', () => {
    expect(progressView({ page: 0, pages: 0, step: 'convert' }, 'hwp').text).toBe('한글(HWP) 문서 변환 중…')
    expect(progressView({ page: 0, pages: 0, step: 'convert' }, 'office').text).toBe('Office 문서 변환 중…')
  })

  it('쪽·그림 진행 표시', () => {
    expect(progressView({ page: 3, pages: 10, step: 'ocr' }, 'ocr').text).toBe('글자 인식(OCR) 중… 쪽 3/10')
    expect(progressView({ page: 2, pages: 5, step: 'figures' }, 'ocr').text).toBe('그림·표 읽는 중… 그림 2/5')
  })

  it('요약 단계 진행 표시 (IF-02 ?stream=1)', () => {
    expect(progressView({ page: 1, pages: 2, step: 'note' }).text).toBe('긴 문서를 나눠 메모하는 중… 조각 1/2')
    expect(progressView({ page: 3, pages: 4, step: 'section' }).text).toBe('구간별로 요약 중… 구간 3/4')
    expect(progressView({ page: 0, pages: 0, step: 'final' })).toEqual({ text: '최종 요약 작성 중…', pct: null })
  })
})

describe('summaryLabel', () => {
  it('차례 전이면 대기 중…', () => {
    expect(summaryLabel('sections', '', '')).toBe('대기 중…')
    expect(summaryLabel('default', '', ' (대기 2번째)')).toBe('대기 중… (대기 2번째)')
  })

  it('차례면 요약 중…', () => {
    expect(summaryLabel('sections', ' (2/8구간)', null)).toBe('구간별로 요약 중… (2/8구간)')
    expect(summaryLabel('default', '', null)).toBe('요약 중…')
  })
})
