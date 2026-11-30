// 화면 정의서 4장 메시지 정의 (MSG-01 ~ 08)
// MSG-01: 요구사항 정의서 FR-01 이 이미지·한글 파일도 받으므로 문구에 함께 적었다 (백엔드 errors.py 와 같은 범위).

export const MSG = {
  'MSG-01': 'PDF·이미지·HWP 파일만 업로드할 수 있습니다.',
  'MSG-02': '파일 크기는 20MB 이하여야 합니다.',
  'MSG-03': '문서에서 텍스트를 읽지 못했습니다. 다른 파일로 시도해 주세요.',
  'MSG-04': '요약에 실패했습니다. 다시 시도하거나 다른 모델을 선택해 주세요.',
  'MSG-05': '서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.',
  'MSG-06': '검색 결과가 없습니다.',
  'MSG-07': '문서 내용이 외부 AI 서비스로 전송됩니다. 민감한 문서는 로컬 모델을 사용하세요.',
  'MSG-08': '요약이 완료되었습니다.',
} as const

export type MsgId = keyof typeof MSG

export function sizeLimitMessage(maxMb: number): string {
  return `파일 크기는 ${maxMb}MB 이하여야 합니다.`
}

export const HWP_UNAVAILABLE = 'HWP 변환기가 설치되지 않아 한글 파일을 처리할 수 없습니다. 관리자에게 문의하세요 (README \'HWP 변환기\').'
