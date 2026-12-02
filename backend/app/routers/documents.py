"""문서 API: IF-01 업로드·추출, IF-02 요약, IF-03 목록·검색, IF-04 상세, IF-05 다운로드, 요약 결과 삭제 (v0.22)."""
from __future__ import annotations

import json
import logging
import mimetypes
import queue
import threading
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse

from .. import config, db
from ..errors import AppError, NotFound
from ..schemas import (DeleteResponse, DocumentDetail, ListItem, ListResponse, SummaryMode, SummaryRequest,
                       SummaryResponse, UploadResponse)
from ..services import export, extract, hwp, office, search, summarize
from ..services.ai import normalize_llm

router = APIRouter(prefix="/api/documents", tags=["documents"])
log = logging.getLogger("pdfbrief.api")


def _ai(request: Request):
    return request.app.state.ai


def _doc_or_404(doc_id: int) -> dict:
    d = db.get_document(doc_id)
    if not d:
        raise NotFound(f"document {doc_id}")
    return d


# ------------------------------------------------------------------ IF-01
def _store_upload(cfg: dict, data: bytes, name: str, kind: str, ex: extract.Extracted, image_ocr) -> UploadResponse:
    """추출 결과를 저장하고 IF-01 응답을 만든다 (일반·스트리밍 공용)."""
    pages, ocr_model, took, converted = ex
    up_dir = config.resolve(cfg.get("storage", {}).get("data_dir", "data")) / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    stored = up_dir / f"{uuid.uuid4().hex}{Path(name).suffix.lower()}"
    paths = [stored]
    if converted is not None:
        paths.append(extract.preview_path(stored, kind))
    try:
        stored.write_bytes(data)                              # 원본은 항상 그대로 보관
        if converted is not None:                            # HWP·Office 미리보기 PDF
            paths[1].write_bytes(converted)
        doc_id = db.create_document(name, stored, len(data), kind, pages, ocr_model, round(took, 2))
    except Exception:
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.exception("failed to clean up upload file %s", path)
        raise
    ocr_pages = [p["page_no"] for p in pages if p["source"] == "ocr" or p.get("ocr_regions")]
    log.info("upload document=%s file=%r pages=%d ocr_pages=%s image_ocr=%s extract=%.2fs",
             doc_id, name, len(pages), ocr_pages, image_ocr, took)
    return UploadResponse(document_id=doc_id, file_name=name, page_count=len(pages), ocr_used=bool(ocr_pages),
                          ocr_pages=ocr_pages, extract_s=round(took, 2))


def _stream_events(what: str, work):
    """진행 NDJSON 줄 생성기: {"page", "pages", "step"} … 마지막 줄 {"done": true, "result" | "error"}.
    work(on_progress) 는 별도 스레드에서 돌리고 (결과 모델을 돌려줌), 진행 알림을 큐로 받아 한 줄씩 내보낸다."""
    q: queue.Queue = queue.Queue()

    def worker():
        try:
            q.put({"done": True, "result": work(q.put).model_dump()})
        except AppError as e:
            log.warning("%s: %s %s (%s)", what, e.code, e.detail, e.msg_id)
            q.put({"done": True, "error": e.payload()["error"]})
        except Exception as e:                                # 처리 못 한 오류도 스트림 형식으로
            log.exception("streamed %s failed", what)
            q.put({"done": True, "error": {"code": "INTERNAL", "msg_id": None,
                                           "message": "서버 내부 오류가 발생했습니다.", "detail": str(e)[:300]}})

    threading.Thread(target=worker, daemon=True).start()
    while True:
        ev = q.get()
        yield json.dumps(ev, ensure_ascii=False) + "\n"
        if ev.get("done"):
            break


@router.post("", response_model=UploadResponse, summary="IF-01 업로드 및 텍스트·OCR 추출")
def upload(request: Request, file: UploadFile = File(...),
           image_ocr: bool | None = Form(None, description="글자가 있는 쪽의 그림(그래프·캡처)도 읽기. 생략하면 설정 기본값(켬) — false 로 문서마다 끌 수 있음"),
           stream: bool = Query(False, description="1 이면 진행 상황을 NDJSON 줄로 보내고 마지막 줄에 결과 (화면 진행 막대용)")):
    cfg = config.get()
    data = file.file.read()
    name = Path(file.filename or "upload").name
    kind = extract.validate(data, name, cfg)                  # 형식·크기 오류는 스트리밍 전에 일반 오류 응답으로
    if stream:
        ai = _ai(request)
        work = lambda progress: _store_upload(cfg, data, name, kind, extract.extract(   # noqa: E731
            data, kind, ai, cfg, image_ocr=image_ocr, on_progress=progress), image_ocr)
        return StreamingResponse(_stream_events(f"upload {name!r}", work), media_type="application/x-ndjson")
    ex = extract.extract(data, kind, _ai(request), cfg, image_ocr=image_ocr)
    return _store_upload(cfg, data, name, kind, ex, image_ocr)


# ------------------------------------------------------------------ IF-02
@router.post("/{doc_id}/summary", response_model=SummaryResponse, summary="IF-02 키워드 분류 및 요약")
def summarize_document(doc_id: int, request: Request, background: BackgroundTasks, body: SummaryRequest | None = None,
                       stream: bool = Query(False, description="1 이면 진행 상황(조각 메모·구간·최종 요약)을 NDJSON 줄로 보내고 마지막 줄에 결과")):
    cfg = config.get()
    _doc_or_404(doc_id)
    body = body or SummaryRequest()
    ai = _ai(request)
    if stream:
        work = lambda progress: _summarize(doc_id, ai, cfg, body, background, progress)   # noqa: E731
        return StreamingResponse(_stream_events(f"summary {doc_id}", work), media_type="application/x-ndjson")
    return _summarize(doc_id, ai, cfg, body, background)


def _summarize(doc_id: int, ai, cfg: dict, body: SummaryRequest, background: BackgroundTasks,
               on_progress=None) -> SummaryResponse:
    llm = normalize_llm(body.llm)
    pages = db.get_pages(doc_id)
    summary, keywords, model, took = summarize.summarize(pages, llm, ai, cfg, mode=body.mode, on_progress=on_progress)
    db.save_summary(doc_id, summary, keywords, llm, model, round(took, 2))
    background.add_task(search.index_safely, doc_id, ai, cfg)          # 유사 문서 검색용 색인 (응답 후)
    log.info("summary document=%s llm=%s mode=%s sections=%d model=%s keywords=%d elapsed=%.2fs",
             doc_id, llm, body.mode, len(summary["sections"]), model, len(keywords), took)
    return SummaryResponse(document_id=doc_id, summary=summary, keywords=keywords, llm=llm, llm_model=model,
                           elapsed_s=round(took, 2))


# ------------------------------------------------------------------ IF-03
@router.get("", response_model=ListResponse, summary="IF-03 문서 목록·검색 (문서명·키워드)")
def list_documents(request: Request, q: str | None = None, page: int = Query(1, ge=1)):
    size = int(config.get().get("search", {}).get("page_size", 10))
    rows, total = db.list_documents(q, page, size, _ai(request).embed_model())   # 행 = 요약 결과 (문서 × 방식)
    kws = db.keywords_for_results([(d["id"], d["summary_mode"]) for d in rows if d["summary_mode"]])   # 한 번에
    items = [ListItem(document_id=d["id"], file_name=d["file_name"], created_at=d["created_at"],
                      page_count=d["page_count"], keywords=kws.get((d["id"], d["summary_mode"]), []),
                      summarized=d["summary_mode"] is not None, mode=d["summary_mode"],
                      summarized_at=d["summarized_at"], result_count=d["result_count"], doc_modes=d["doc_modes"],
                      index_status=d["index_state"], index_error=d["index_error"] if d["index_state"] == "failed" else None)
             for d in rows]
    return ListResponse(items=items, total=total, page=page, page_size=size)


# ------------------------------------------------------------------ IF-04
@router.get("/{doc_id}", response_model=DocumentDetail, summary="IF-04 문서 상세 (원문·요약·키워드)")
def detail(doc_id: int, mode: SummaryMode | None = Query(None, description="볼 요약 방식. 생략하거나 그 방식 결과가 없으면 가장 최근 결과")):
    d = _doc_or_404(doc_id)
    pages = db.get_pages(doc_id)
    s = (db.get_summary(doc_id, mode) if mode else None) or db.get_summary(doc_id)
    return DocumentDetail(
        document_id=d["id"], file_name=d["file_name"], file_size=d["file_size"], file_type=d["file_type"],
        page_count=d["page_count"], ocr_used=bool(d["ocr_used"]), ocr_model=d["ocr_model"], created_at=d["created_at"],
        text="\n\n".join(p["text"] for p in pages), pages=pages,
        summary={k: s[k] for k in ("overview", "key_points", "conclusion", "mode", "sections")} if s else None,
        modes=db.summary_modes(doc_id),
        keywords=db.get_keywords(doc_id, s["mode"]) if s else [], llm=s["llm"] if s else None,
        llm_model=s["llm_model"] if s else None)


@router.get("/{doc_id}/file", summary="미리보기용 파일 (PDF·이미지는 원본, HWP·Office 는 변환 PDF)")
def original(doc_id: int):
    d = _doc_or_404(doc_id)
    path = Path(d["stored_path"])
    if d["file_type"] in ("hwp", "office"):
        conv = hwp.to_pdf if d["file_type"] == "hwp" else office.to_pdf
        pdf = extract.preview_path(path, d["file_type"])
        if not pdf.exists():                                  # 사이드카가 없으면(예: 수동 삭제) 지금 변환해 저장
            if not path.exists():
                raise NotFound("원본 파일이 없음")
            pdf.write_bytes(conv(path.read_bytes(), path.suffix, config.get())[0])
        return FileResponse(pdf, media_type="application/pdf", filename=f"{Path(d['file_name']).stem}.pdf")
    if not path.exists():
        raise NotFound("원본 파일이 없음")
    media = mimetypes.guess_type(d["file_name"])[0] or "application/octet-stream"
    return FileResponse(path, media_type=media, filename=d["file_name"])


# ------------------------------------------------------------------ IF-05
@router.get("/{doc_id}/download", summary="IF-05 요약 파일 다운로드 (txt | pdf)")
def download(doc_id: int, format: str = Query("txt", pattern="^(txt|pdf)$"),
             mode: SummaryMode | None = Query(None, description="내려받을 요약 방식. 생략하면 가장 최근 결과")):
    d = _doc_or_404(doc_id)
    s = db.get_summary(doc_id, mode)
    if not s:
        if mode and db.get_summary(doc_id):
            raise NotFound(f"summary {doc_id}/{mode}")
        raise AppError("요약 전 문서", message="아직 요약하지 않은 문서입니다.")
    lines = export.summary_lines(d, s, db.get_keywords(doc_id, s["mode"]), s["llm_model"])
    data = export.to_txt(lines) if format == "txt" else export.to_pdf(lines)
    fname = f"{Path(d['file_name']).stem}_summary.{format}"
    media = "text/plain; charset=utf-8" if format == "txt" else "application/pdf"
    disp = f"attachment; filename=\"summary.{format}\"; filename*=UTF-8''{quote(fname)}"   # 한글 파일명
    return Response(data, media_type=media, headers={"Content-Disposition": disp})


# ------------------------------------------------------------------ 요약 결과 삭제 (v0.22)
@router.delete("/{doc_id}", response_model=DeleteResponse, summary="요약 결과 삭제 (마지막 결과면 업로드 파일·원문·색인까지)")
def delete(doc_id: int, mode: SummaryMode | None = Query(None, description="지울 요약 방식. 생략하면 문서 전체(요약 전 문서 포함)")):
    try:
        doc = db.delete_result(doc_id, mode)
    except KeyError as e:
        raise NotFound(str(e)) from e
    if doc is not None:                                        # 문서까지 지웠으면 디스크의 원본·변환 PDF 도 정리 (용량)
        _remove_files(doc)
    log.info("delete document=%s mode=%s document_deleted=%s", doc_id, mode, doc is not None)
    return DeleteResponse(document_id=doc_id, mode=mode, document_deleted=doc is not None)


def _remove_files(doc: dict) -> None:
    """업로드 폴더 안의 원본과 변환 PDF 사이드카만 지운다 (DB 경로가 폴더 밖을 가리키면 손대지 않음). 실패해도 삭제는 성공으로."""
    up_dir = (config.resolve(config.get().get("storage", {}).get("data_dir", "data")) / "uploads").resolve()
    stored = Path(doc["stored_path"])
    targets = {stored, extract.preview_path(stored, doc["file_type"])}
    for f in targets:
        try:
            f = f.resolve()
            if f.parent != up_dir:
                log.warning("delete: 업로드 폴더 밖 파일은 지우지 않음 %s", f)
                continue
            f.unlink(missing_ok=True)
        except OSError as e:
            log.warning("delete: 파일 삭제 실패 %s (%s)", f, e)
