import { describe, expect, it } from 'vitest'
import { testWaitMs } from './timeout'

describe('testWaitMs (테스트용 대기 오버라이드)', () => {
  it('기본은 null (정상 타임아웃 사용)', () => {
    expect(testWaitMs(null)).toBeNull()
    expect(testWaitMs({ getItem: () => null })).toBeNull()
  })

  it('waitS 초가 있으면 ms 로 고정', () => {
    expect(testWaitMs({ getItem: () => '5' })).toBe(5000)
  })

  it('0·음수·숫자아님은 무시', () => {
    expect(testWaitMs({ getItem: () => '0' })).toBeNull()
    expect(testWaitMs({ getItem: () => '-3' })).toBeNull()
    expect(testWaitMs({ getItem: () => 'abc' })).toBeNull()
  })
})
