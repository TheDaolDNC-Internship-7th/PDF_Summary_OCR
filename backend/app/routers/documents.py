"""문서 API: IF-01 업로드·추출, IF-02 요약, IF-03 목록·검색, IF-04 상세, IF-05 다운로드, 요약 결과 삭제 (v0.22)."""
from __future__ import annotations

import json
import logging
import mimetypes
import queue
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse

from .. import config, db, policy
from ..errors import AppError, Cancelled, JobCancelled, JobTimeout, NotFound, Timeout
from ..schemas import (
    DeleteResponse,
    DocumentDetail,
    ListItem,
    ListResponse,
    ProcessRequest,
    StageAccepted,
    SummaryMode,
    SummaryRequest,
    SummaryResponse,
    UploadAccepted,
    UploadResponse,
)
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
def _content_hash(data: bytes) -> str:
    """업로드 바이트의 SHA-256 — 동일 내용 판정용 ID (파일명 무관)."""
    import hashlib
    return hashlib.sha256(data).hexdigest()


def _discard_staged(stored: Path, kind: str | None) -> None:
    """추출 실패 시 업로드 잔해(원본·미리보기 사이드카)를 지운다."""
    try:
        stored.unlink(missing_ok=True)
        if kind:
            extract.preview_path(stored, kind).unlink(missing_ok=True)
    except OSError:
        log.warning("staged file cleanup failed: %s", stored, exc_info=True)


def _store_upload(cfg: dict, data: bytes, name: str, kind: str, ex: extract.Extracted, image_ocr,
                  content_hash: str | None = None, pre_stored: Path | None = None) -> UploadResponse:
    """추출 결과를 저장하고 IF-01 응답을 만든다.
    pre_stored 가 있으면(워커 경로) 그 파일을 쓰고, 없으면(직접 호출 — 현재 없음) 새로 쓴다.
    업로드마다 새 문서·새 작업을 만든다 (같은 파일을 다시 올려도 합치지 않음)."""
    pages, ocr_model, took, converted = ex
    ocr_pages = [p["page_no"] for p in pages if p["source"] == "ocr" or p.get("ocr_regions")]
    up_dir = config.resolve(cfg.get("storage", {}).get("data_dir", "data")) / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    stored = pre_stored or (up_dir / f"{uuid.uuid4().hex}{Path(name).suffix.lower()}")
    paths = [stored]
    if converted is not None:
        paths.append(extract.preview_path(stored, kind))
    try:
        if pre_stored is None:
            stored.write_bytes(data)                          # 원본은 항상 그대로 보관 (워커 경로는 접수 때 이미 씀)
        if converted is not None:                            # HWP·Office 미리보기 PDF
            paths[1].write_bytes(converted)
        doc_id = db.create_document(name, stored, len(data), kind, pages, ocr_model, round(took, 2),
                                    content_hash=content_hash)
    except Exception:
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.exception("failed to clean up upload file %s", path)
        raise
    log.info("upload document=%s file=%r pages=%d ocr_pages=%s image_ocr=%s extract=%.2fs",
             doc_id, name, len(pages), ocr_pages, image_ocr, took)
    return UploadResponse(document_id=doc_id, file_name=name, page_count=len(pages), ocr_used=bool(ocr_pages),
                          ocr_pages=ocr_pages, extract_s=round(took, 2))


def _record_extract(job_id: str, ev) -> None:
    """추출 진행 1건을 작업 레지스트리에 기록한다 (알약용). 취소·기한초과된 작업은 중단 신호를 올린다."""
    from ..services import jobs as jobstore
    if jobstore.is_cancelled(job_id):
        raise JobCancelled(f"job {job_id} cancelled during extract")
    if jobstore.deadline_exceeded(job_id):
        raise JobTimeout(f"job {job_id} exceeded job timeout during extract")
    try:
        if isinstance(ev, dict):
            jobstore.update_progress(job_id, {"stage": "extracting", "step": ev.get("step"),
                                              "page": ev.get("page"), "pages": ev.get("pages")})
    except Exception:
        log.debug("progress record failed job=%s", job_id, exc_info=True)   # 알림 실패가 추출을 막지 않게 (원인은 남긴다)


def _stream_events(what: str, work):
    """진행 NDJSON 줄 생성기: {"page", "pages", "step"} … 마지막 줄 {"done": true, "result" | "error"}.
    work(on_progress) 는 별도 스레드에서 돌리고 (결과 모델을 돌려줌), 진행 알림을 큐로 받아 한 줄씩 내보낸다."""
    q: queue.Queue = queue.Queue()

    def worker():
        try:
            q.put({"done": True, "result": work(q.put).model_dump()})
        except JobCancelled:
            log.info("%s: cancelled", what)
            q.put({"done": True, "error": Cancelled("스트리밍 중 취소됨").payload()["error"]})
        except JobTimeout:
            log.info("%s: job timeout", what)
            q.put({"done": True, "error": Timeout("스트리밍 중 제한 시간 초과").payload()["error"]})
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


def run_upload_job(job_id: str) -> int:
    """워커용 업로드 처리: 추출 → 저장 → 문서 연결. 문서 ID 를 돌려준다.
    진행·취소·기한은 작업 레지스트리로 확인한다. 실패하면 잔해(원본·미리보기)를 지우고
    AppError(JobCancelled/JobTimeout 포함)를 던진다 — 워커가 실패로 기록한다."""
    from ..services import jobs as jobstore
    job = jobstore._peek(job_id)
    if job is None or job["document_id"] is not None:
        raise JobCancelled(f"job {job_id} vanished before extract")
    cfg = config.get()
    ai, stored = job["ai"], Path(job["file_path"])
    on_progress = lambda ev: _record_extract(job_id, ev)   # noqa: E731
    try:
        data = stored.read_bytes()
        res = _store_upload(cfg, data, job["file_name"], job["kind"],
                            extract.extract(data, job["kind"], ai, cfg,
                                            image_ocr=job["image_ocr"], on_progress=on_progress),
                            job["image_ocr"],
                            content_hash=job.get("content_hash"), pre_stored=stored)
    except Exception:
        _discard_staged(stored, job.get("kind"))
        raise
    jobstore.link_document(job_id, res.document_id, res.file_name)
    return res.document_id


@router.post("", status_code=202, response_model=UploadAccepted, summary="IF-01 업로드 접수 (추출·요약은 워커가 순차 처리)")
def upload(request: Request, file: UploadFile = File(...),
           image_ocr: bool | None = Form(None, description="글자가 있는 쪽의 그림(그래프·캡처)도 읽기. 생략하면 설정 기본값(켬) — false 로 문서마다 끌 수 있음"),
           mode: str = Form("default", description="요약 방식 (기본·구간별). 접수 때 확정하고, 추출 완료 후 이 방식으로 바로 요약까지 간다")):
    cfg = config.get()
    data = file.file.read()
    name = Path(file.filename or "upload").name
    kind = extract.validate(data, name, cfg)                  # 형식·크기 오류는 접수 전에 일반 오류 응답으로
    if mode not in ("default", "sections"):
        raise AppError(f"지원하지 않는 요약 방식: {mode}", message="요약 방식을 확인해 주세요.")
    from ..services import jobs as jobstore
    content_hash = _content_hash(data)   # 기록용 (판정에 쓰지 않음, UUID 통일)
    up_dir = config.resolve(cfg.get("storage", {}).get("data_dir", "data")) / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    stored = up_dir / f"{uuid.uuid4().hex}{Path(name).suffix.lower()}"
    try:
        stored.write_bytes(data)                              # 원본은 접수 때 바로 보관 (추출은 워커가 읽음)
    except OSError:
        try:
            stored.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    tracked = jobstore.create_upload_job(name, _ai(request), content_hash=content_hash, mode=mode,
                                         file_path=str(stored), kind=kind, image_ocr=image_ocr)
    log.info("upload accepted job=%s file=%r bytes=%d mode=%s", tracked["job_id"], name, len(data), mode)
    return UploadAccepted(job_id=tracked["job_id"], file_name=name)


# ------------------------------------------------- 전송 적재 (처리와 분리)
# 파일 선택 시점에 바이트만 먼저 올려두고(upload UUID 확보), 시작하기는 처리만 트리거한다.
# 적재는 작업을 등록하지 않는다 — 워커 큐에 들지 않고, 만료되면 스윕이 파일까지 지운다.
_staged: dict[str, dict] = {}   # upload_id → {path, name, kind, content_hash, size, created}
_staged_lock = threading.Lock()
_STAGED_MAX = 32                # 적재 상한 (넘으면 가장 오래된 것부터 버린다)


def _staged_ttl_s() -> float:
    try:
        return float((config.get().get("jobs") or {}).get("staged_ttl_s", policy.STAGED_TTL_S))
    except (TypeError, ValueError):
        return float(policy.STAGED_TTL_S)


def _sweep_staged() -> None:
    """만료·초과된 적재를 버린다 (호출자가 _staged_lock 을 잡고 들어온다)."""
    now = time.time()
    ttl = _staged_ttl_s()
    olds = [k for k, v in _staged.items() if now - v["created"] > ttl]
    while len(_staged) - len(olds) > _STAGED_MAX:
        oldest = min(_staged, key=lambda k: _staged[k]["created"])
        if oldest in olds:
            break
        olds.append(oldest)
    for k in olds:
        v = _staged.pop(k, None)
        if v is None:
            continue
        try:
            Path(v["path"]).unlink(missing_ok=True)
        except OSError:
            log.debug("staged sweep cleanup failed: %s", v["path"], exc_info=True)
        log.info("staged upload expired: %s file=%r", k, v["name"])


@router.post("/stage", status_code=201, response_model=StageAccepted, summary="전송 적재 (바이트 보관만 — 작업 미등록)")
def stage(request: Request, file: UploadFile = File(...)):
    cfg = config.get()
    data = file.file.read()
    name = Path(file.filename or "upload").name
    kind = extract.validate(data, name, cfg)                  # 형식·크기·서명 오류는 적재 전에 일반 오류 응답으로
    content_hash = _content_hash(data)
    up_dir = config.resolve(cfg.get("storage", {}).get("data_dir", "data")) / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    stored = up_dir / f"staged-{uuid.uuid4().hex}{Path(name).suffix.lower()}"
    try:
        stored.write_bytes(data)
    except OSError:
        try:
            stored.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    upload_id = uuid.uuid4().hex
    with _staged_lock:
        _sweep_staged()
        _staged[upload_id] = {"path": str(stored), "name": name, "kind": kind,
                              "content_hash": content_hash, "size": len(data), "created": time.time()}
    log.info("staged upload=%s file=%r bytes=%d kind=%s", upload_id, name, len(data), kind)
    return StageAccepted(upload_id=upload_id, file_name=name,
                         content_hash=content_hash, kind=kind, size=len(data))


@router.post("/process", status_code=202, response_model=UploadAccepted, summary="적재된 전송의 처리 시작 (워커 큐 등록)")
def process_staged(request: Request, body: ProcessRequest):
    if body.mode not in ("default", "sections"):
        raise AppError(f"지원하지 않는 요약 방식: {body.mode}", message="요약 방식을 확인해 주세요.")
    from ..services import jobs as jobstore
    with _staged_lock:
        _sweep_staged()
        entry = _staged.pop(body.upload_id, None)
    if entry is None or not Path(entry["path"]).exists():
        raise NotFound("적재된 전송이 만료됐습니다. 파일을 다시 선택해 주세요.")
    tracked = jobstore.create_upload_job(entry["name"], _ai(request), content_hash=entry["content_hash"],
                                         mode=body.mode, file_path=entry["path"],
                                         kind=entry["kind"], image_ocr=body.image_ocr)
    log.info("process staged=%s job=%s file=%r mode=%s", body.upload_id, tracked["job_id"],
             entry["name"], body.mode)
    return UploadAccepted(job_id=tracked["job_id"], file_name=entry["name"])


@router.delete("/stage/{upload_id}", summary="적재된 전송 취소 (파일까지 지움)")
def unstage(upload_id: str):
    with _staged_lock:
        _sweep_staged()
        entry = _staged.pop(upload_id, None)
    if entry is None:
        return {"cancelled": False}
    try:
        Path(entry["path"]).unlink(missing_ok=True)
    except OSError:
        log.debug("unstage cleanup failed: %s", entry["path"], exc_info=True)
    return {"cancelled": True}


# ------------------------------------------------------------------ IF-02
@router.post("/{doc_id}/summary", response_model=SummaryResponse, summary="IF-02 키워드 분류 및 요약")
def summarize_document(doc_id: int, request: Request, body: SummaryRequest | None = None,
                       stream: bool = Query(False, description="1 이면 진행 상황(조각 메모·구간·최종 요약)을 NDJSON 줄로 보내고 마지막 줄에 결과")):
    cfg = config.get()
    _doc_or_404(doc_id)
    body = body or SummaryRequest()
    ai = _ai(request)
    if stream:
        work = lambda progress: _summarize(doc_id, ai, cfg, body, progress)   # noqa: E731
        return StreamingResponse(_stream_events(f"summary {doc_id}", work), media_type="application/x-ndjson")
    return _summarize(doc_id, ai, cfg, body)


def _summarize(doc_id: int, ai, cfg: dict, body: SummaryRequest, on_progress=None) -> SummaryResponse:
    """한 번에 한 파일: 파이프라인을 점유하고 통째로 처리 (변환·인식·OCR·임베딩·요약 직렬, D24).
    스트리밍(?stream=1)이면 이 함수가 스트림 스레드에서 돈다.
    작업 기록이 없는 직접 호출도 전체 기한(jobs.timeout_s)을 넘기면 중단한다."""
    from ..services import jobs as jobstore
    timeout_s = jobstore.job_timeout_s(cfg)
    t0 = time.time()                                      # 직접 호출은 기록이 없어 진입부터 하나만 잰다
    jobstore.wait_acquire_pipeline(timeout_s=timeout_s)

    def _guard(ev) -> None:
        if time.time() - t0 > timeout_s:
            raise JobTimeout(f"direct summary {doc_id} exceeded job timeout ({timeout_s:.0f}s)")
        if on_progress is not None:
            on_progress(ev)
    try:
        llm = normalize_llm(body.llm)
        pages = db.get_pages(doc_id)
        summary, keywords, model, took = summarize.summarize(pages, llm, ai, cfg, mode=body.mode, on_progress=_guard)
        db.save_summary(doc_id, summary, keywords, llm, model, round(took, 2))
        search.index_safely(doc_id, ai, cfg)   # 임베딩 색인도 점유 안에서 (다음 파일과 겹치지 않게)
        log.info("summary document=%s llm=%s mode=%s sections=%d model=%s keywords=%d elapsed=%.2fs",
                 doc_id, llm, body.mode, len(summary["sections"]), model, len(keywords), took)
        return SummaryResponse(document_id=doc_id, summary=summary, keywords=keywords, llm=llm, llm_model=model,
                               elapsed_s=round(took, 2))
    except JobTimeout:
        raise Timeout(f"요약 제한 시간({timeout_s:.0f}s) 초과")
    finally:
        jobstore.release_pipeline()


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
        content_hash=d.get("content_hash"),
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
