// 추출·요약 진행률 (WS 스냅샷·작업 조회 폴링으로 받는다).
export interface ExtractProgress {
  page: number
  pages: number
  step: string
  delta?: string   // IF-02 최종 요약 단계: 생성 중인 JSON 조각
}
