import type { IndexStatus, SummaryMode } from '../api/types'

// v0.22: 목록 행 = 요약 결과(문서 × 요약 방식)
export interface ListRow {
  document_id: number; file_name: string; created_at: string; keywords: string[]; score?: number
  mode?: SummaryMode | null; summarized_at?: string | null; result_count?: number; doc_modes?: SummaryMode[]
  index_status?: IndexStatus | null; index_error?: string | null
}

export const listRowKey = (r: { document_id: number; mode?: SummaryMode | null }) => `${r.document_id}:${r.mode ?? '-'}`
