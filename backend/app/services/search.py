"""유사 문서 검색 (FR-14, IF-06).

요약이 끝난 문서는 본문을 청크로 나눠 임베딩해 저장한다(백그라운드).
- 질의 문장: 질의 벡터와 각 문서 청크의 최대 유사도
- 기준 문서: 그 문서 청크들의 평균 벡터로 같은 방식 (자기 자신 제외)
유사도 계산은 PostgreSQL pgvector 가 한다 (코사인 거리 <=>, HNSW 인덱스).
"""
from __future__ import annotations

import logging

import numpy as np

from .. import db
from ..errors import AIFailed, NotFound
from .ai import AIService

from model_bench.text_blocks import strip_block_markers

log = logging.getLogger("pdfbrief.search")


def chunk_pages(pages: list[dict], size: int) -> list[dict]:
    """문단 경계를 살려 size 글자 안팎의 조각으로 [{page_no, text}]."""
    out = []
    for p in pages:
        buf = ""
        for para in [x.strip() for x in strip_block_markers(p["text"]).split("\n") if x.strip()]:   # [종류] 표시는 색인 제외
            if buf and len(buf) + len(para) > size:
                out.append({"page_no": p["page_no"], "text": buf})
                buf = ""
            while len(para) > size:
                out.append({"page_no": p["page_no"], "text": para[:size]})
                para = para[size:]
            buf = f"{buf}\n{para}" if buf else para
        if buf:
            out.append({"page_no": p["page_no"], "text": buf})
    return out


def index_document(doc_id: int, ai: AIService, cfg: dict) -> int:
    pages = db.get_pages(doc_id)
    chunks = chunk_pages(pages, int(cfg.get("search", {}).get("chunk_chars", 800)))
    if not chunks:
        return 0
    vectors, model = [], ai.embed_model()
    for i in range(0, len(chunks), 16):
        batch = chunks[i:i + 16]
        v, model = ai.embed([c["text"] for c in batch])
        if len(v) != len(batch):
            raise AIFailed(f"임베딩 응답 개수 {len(v)} ≠ 요청 문단 수 {len(batch)}")
        if any(len(vector) != db.EMBED_DIM for vector in v):
            raise AIFailed(f"임베딩 차원이 DB 컬럼 VECTOR({db.EMBED_DIM})과 다름")
        vectors += v
    dim = len(vectors[0]) if vectors else 0
    if dim != db.EMBED_DIM:
        raise AIFailed(f"임베딩 차원 {dim} ≠ DB 컬럼 VECTOR({db.EMBED_DIM}). 임베딩 모델을 바꿨다면 스키마도 바꿔야 함")
    db.save_chunks(doc_id, [{**c, "vector": v} for c, v in zip(chunks, vectors)], model)
    log.info("indexed document=%s chunks=%d model=%s", doc_id, len(chunks), model)
    return len(chunks)


def index_safely(doc_id: int, ai: AIService, cfg: dict) -> None:
    """요약 응답 후 백그라운드에서 실행 — 실패해도 요약 결과에는 영향 없음."""
    try:
        index_document(doc_id, ai, cfg)
    except Exception as e:
        log.warning("임베딩 색인 실패 document=%s: %s", doc_id, e)


def similar(ai: AIService, cfg: dict, q: str | None = None, document_id: int | None = None,
            top_k: int | None = None) -> tuple[list[tuple[int, float]], int]:
    """[(document_id, score)] 유사도 높은 순, 색인된 문서 수."""
    top_k = top_k or int(cfg.get("search", {}).get("top_k", 10))
    model = ai.embed_model()
    indexed = db.indexed_count(model)
    if document_id is not None:
        if db.get_document(document_id) is None:
            raise NotFound(f"document {document_id}")
        qv = db.document_centroid(document_id, model)
        if qv is None:                                  # 아직 색인 전이면 지금 만든다
            index_document(document_id, ai, cfg)
            qv = db.document_centroid(document_id, model)
            indexed = db.indexed_count(model)
        if qv is None:
            return [], indexed
    else:
        if indexed == 0:
            return [], 0
        qv = np.asarray(ai.embed([q or ""])[0][0], dtype=np.float32)
    ranked = db.nearest_documents(qv, model, top_k, exclude=document_id)
    return [(d, round(s, 4)) for d, s in ranked], indexed
