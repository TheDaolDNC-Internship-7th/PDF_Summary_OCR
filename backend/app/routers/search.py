"""IF-06 유사 문서 검색 + 색인 관리."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request

from .. import config, db
from ..errors import AppError
from ..schemas import SimilarItem, SimilarResponse
from ..services import search

router = APIRouter(prefix="/api/search", tags=["search"])


@router.get("/similar", response_model=SimilarResponse, summary="IF-06 임베딩 유사 문서 검색")
def similar(request: Request, q: str | None = None, document_id: int | None = None,
            top_k: int | None = Query(None, ge=1, le=50)):
    if not (q and q.strip()) and document_id is None:
        raise AppError("q 또는 document_id 필요", message="검색할 문장을 입력해 주세요.")
    ranked, indexed = search.similar(request.app.state.ai, config.get(), q=q, document_id=document_id, top_k=top_k)
    ids = [d for d, _ in ranked]
    docs, kws = db.documents_by_ids(ids), db.keywords_for(ids)
    items = [SimilarItem(document_id=d, file_name=docs[d]["file_name"], created_at=docs[d]["created_at"],
                         keywords=kws.get(d, []), score=s)
             for d, s in ranked if d in docs]
    return SimilarResponse(items=items, indexed_documents=indexed)


@router.post("/reindex", summary="임베딩이 없는 문서를 색인 (모델을 바꿨거나 색인이 실패했을 때)")
def reindex(request: Request):
    ai, cfg = request.app.state.ai, config.get()
    todo = db.documents_without_chunks(ai.embed_model())
    done = sum(1 for d in todo if search.index_document(d, ai, cfg) >= 0)
    return {"indexed": done, "model": ai.embed_model()}
