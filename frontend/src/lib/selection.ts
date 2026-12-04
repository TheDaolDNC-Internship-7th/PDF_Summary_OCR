// 목록 다중 선택 (선택 삭제용). 키는 listRowKey(문서:방식) — ID 개념이라 이름 중복과 무관.
import type { ListRow } from './list'
import { listRowKey } from './list'

/** 키 토글 (불변 — 새 Set 반환) */
export function toggleKey(selected: Set<string>, key: string): Set<string> {
  const next = new Set(selected)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  return next
}

/** 행 목록의 전체 키 (선택 삭제 대상은 서버 행만 — 작업중 알약 행 제외) */
export function allRowKeys(rows: ListRow[] | null): string[] {
  return (rows ?? []).map((r) => listRowKey(r))
}

/** 키 집합에 해당하는 행만 추림 (삭제 실행용) */
export function pickRows(rows: ListRow[] | null, keys: Set<string>): ListRow[] {
  return (rows ?? []).filter((r) => keys.has(listRowKey(r)))
}

/** 전체 선택 여부 (헤더 체크박스 표시용) */
export function isAllSelected(rows: ListRow[] | null, selected: Set<string>): boolean {
  const keys = allRowKeys(rows)
  return keys.length > 0 && keys.every((k) => selected.has(k))
}
