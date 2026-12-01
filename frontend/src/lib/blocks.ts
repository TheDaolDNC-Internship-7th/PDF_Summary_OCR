// OCR 네이티브 블록 종류 → 화면 표시 이름 (SCR-04 원문 패널)
const LABELS: Record<string, string> = {
  title: '제목',
  text: '본문',
  table: '표',
  figure: '그림',
  image: '그림',
  picture: '그림',
  chart: '차트',
  formula: '수식',
  list: '목록',
  caption: '그림 설명',
  header: '머리글',
  footer: '바닥글',
}

/** 모르는 종류는 모델이 준 이름 그대로 보여준다 (정보 손실 방지) */
export function blockLabel(type: string): string {
  return LABELS[type.toLowerCase()] ?? type
}

/** PDF 미리보기의 블록 위치 — 쪽 번호와 그 쪽 blocks 배열 안의 순서 (좌표 없는 블록도 셈) */
export type BlockRef = { page: number; index: number }

/** 미리보기 블록과 원문 블록을 잇는 id. 미리보기·App·원문 패널이 모두 이 함수로 만든다 */
export function blockId(docId: number, ref: BlockRef): string {
  return `${docId}:${ref.page}:${ref.index}`
}
