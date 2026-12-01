"""API 요청/응답 형식 (요구사항 정의서 IF-01 ~ IF-06)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class UploadResponse(BaseModel):                 # IF-01
    document_id: int
    file_name: str
    page_count: int
    ocr_used: bool
    ocr_pages: list[int] = Field(default_factory=list, description="OCR 로 읽은 페이지 번호")
    extract_s: float


SummaryMode = Literal["default", "sections"]


class SummaryRequest(BaseModel):                 # IF-02
    llm: Literal["local", "ollama"] = "local"   # 로컬 모델만 (v0.16 ChatGPT 제거). ollama 는 local 의 별칭(요구사항 정의서 표기 호환)
    mode: SummaryMode = Field("default", description="default: 전체 요약 1개 (기존) · sections: 내용 구간별 요약 + 전체 요약")


class KeyPoint(BaseModel):
    title: str
    description: str


class SummarySection(BaseModel):
    """구간별 요약 1개 (mode=sections). 쪽 범위는 원문 기준."""
    title: str
    page_from: int
    page_to: int
    summary: str
    key_points: list[str]


class Summary(BaseModel):
    overview: str
    key_points: list[KeyPoint]
    conclusion: str
    mode: SummaryMode = "default"
    sections: list[SummarySection] = Field(default_factory=list, description="구간별 요약 (sections 모드에서 나눌 수 없으면 빈 목록)")


class Keyword(BaseModel):
    word: str
    category: str
    pages: list[int]


class SummaryResponse(BaseModel):
    document_id: int
    summary: Summary
    keywords: list[Keyword]
    llm: str
    llm_model: str
    elapsed_s: float


class OcrBlock(BaseModel):
    """쪽 안의 블록 1개 (텍스트 레이어 구조 분석 또는 OCR 레이아웃). bbox 는 쪽 기준 0~1000."""
    type: str                                # title | text | table | image | chart | caption …
    text: str = ""                           # 표는 마크다운
    bbox: list[int] | None = None
    rescued: bool = False                    # 그림 읽기 모델(Surya)이 읽은 블록 — 화면 '그림 판독' 표시 (수치 확인 권장)


class PageText(BaseModel):
    page_no: int
    text: str                                # 블록을 '[종류] 내용' 으로 이은 요약·검색용 텍스트
    source: Literal["text_layer", "ocr"]
    blocks: list[OcrBlock] | None = None     # 없으면 None (빈 쪽, 레이아웃 표시가 없는 OCR, v0.13 이전 문서)


class DocumentInfo(BaseModel):
    document_id: int
    file_name: str
    file_size: int
    file_type: str
    page_count: int
    ocr_used: bool
    ocr_model: str | None
    created_at: str


class DocumentDetail(DocumentInfo):              # IF-04
    text: str
    pages: list[PageText]
    summary: Summary | None
    keywords: list[Keyword]
    llm: str | None
    llm_model: str | None


class ListItem(BaseModel):
    document_id: int
    file_name: str
    created_at: str
    page_count: int
    keywords: list[str]
    summarized: bool


class ListResponse(BaseModel):                   # IF-03
    items: list[ListItem]
    total: int
    page: int
    page_size: int


class SimilarItem(BaseModel):
    document_id: int
    file_name: str
    created_at: str
    keywords: list[str]
    score: float


class SimilarResponse(BaseModel):                # IF-06
    items: list[SimilarItem]
    indexed_documents: int
