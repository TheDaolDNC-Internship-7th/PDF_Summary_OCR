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
