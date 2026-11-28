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


class SummaryRequest(BaseModel):                 # IF-02
    llm: Literal["local", "ollama", "openai"] = "local"   # ollama 는 local 의 별칭(요구사항 정의서 표기 호환)


class KeyPoint(BaseModel):
    title: str
    description: str


class Summary(BaseModel):
    overview: str
    key_points: list[KeyPoint]
    conclusion: str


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


class PageText(BaseModel):
    page_no: int
    text: str
    source: Literal["text_layer", "ocr"]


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
