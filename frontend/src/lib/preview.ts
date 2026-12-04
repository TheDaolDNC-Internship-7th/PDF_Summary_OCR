// 슬롯별 서버 원본 미리보기 (지시 4 잔재: file·converted 전역 공유 엇갈림 해소).
// file 은 사용자가 고른 로컬 파일 전용. 서버에서 받아온 바이트(원본 PDF·변환 PDF)는
// 이 슬롯 미리보기에만 둔다 — 업로드·해시 경로로 절대 흘러들어가지 않는다.
import type { SummaryMode } from '../api/types'

export interface SlotPreview {
  docId: number | null      // 이 바이트가 속한 문서 ID (이름이 아닌 ID로만 귀속)
  converted: File | null    // HWP·Office 변환 PDF (서버가 변환해서 준 것)
  serverFile: File | null   // PDF 원본 바이트 (서버 저장본 — 미리보기용)
}

export function blankSlotPreview(): SlotPreview {
  return { docId: null, converted: null, serverFile: null }
}

export function isBlankSlotPreview(p: SlotPreview): boolean {
  return p.docId == null && p.converted == null && p.serverFile == null
}

/** 화면에 그릴 미리보기 파일. 변환본 > 서버 원본 > 고른 로컬 파일 순.
 *  슬롯별로 고르므로 기본·구간별에 다른 문서를 열어도 엇갈리지 않는다. */
export function resolvePreviewFile(p: SlotPreview, file: File | null): File | null {
  return p.converted ?? p.serverFile ?? file
}

/** 이 미리보기가 지금 슬롯 문서 것인지 (overlay·종류 판정의 단일 기준). */
export function previewMatchesDoc(p: SlotPreview, docId: number | null | undefined): boolean {
  return p.docId != null && docId != null && p.docId === docId
}

export type SlotPreviewMap = Record<SummaryMode, SlotPreview>

export function blankSlotPreviewMap(): SlotPreviewMap {
  return { default: blankSlotPreview(), sections: blankSlotPreview() }
}
