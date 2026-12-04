"""요약 작업 큐 API + 실시간 상태 WS (유일한 실시간 경로).

- POST /api/jobs: 같은 문서·방식 진행중이 있으면 이어쓰고, 없으면 새로 등록한다.
  모드 변경은 덮어쓰기가 아니라 나란히 등록한다 — 취소는 사용자가 명시적으로만 한다.
  UUID 통일: 작업 지정은 job_id 로만 한다 (내용·이름으로 찾지 않음).
  문서 나오기 전 예약(upload_job_id)도 받는다 — 추출 중 대기열에 바로 올리고 연결되면 요약 대기열로 푼다.
- GET /api/jobs: 대기중·실행중 우선 + 최근 완료/실패 (디버그·확인용)
- GET /api/jobs/{job_id}: 단건 조회
- WS /api/ws/jobs: 상태 브로드캐스트 (0.5초 간격·변경 시 전송, `watch: all`/`subscribe_doc`).
  헤더 알약·이어보기·완료 대기는 전부 이 WS로 받는다 (폴링 없음).
  업로드도 작업이다: IF-01 시작 시 uploading 으로 등록 → 추출 진행률 기록 → 완료 시 문서 연결(extracted).
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect

from .. import db
from ..policy import WS_BROADCAST_INTERVAL_S
from ..schemas import JobCreate, JobInfo, JobListResponse
from ..services import jobs as jobstore
from ..services.ai import normalize_llm

router = APIRouter(tags=["jobs"])
log = logging.getLogger("pdfbrief.jobs")


@router.post("/api/jobs", response_model=JobInfo, summary="요약 작업 등록 (비동기)")
def create_job(body: JobCreate, request: Request):
    llm = normalize_llm(body.llm)
    document_id = body.document_id
    if document_id is None and body.upload_job_id:
        # 문서 나오기 전 예약: 업로드 작업에 매달아 대기열에 미리 올린다 (연결되면 자동 시작).
        # 이미 연결됐으면(경합) 일반 경로로 넘어가 create_or_reuse 가 이어받는다.
        job = jobstore.create_awaiting_upload(body.upload_job_id, body.mode, llm)
        if job is not None:
            log.info("job %s waiting for upload %s mode=%s (pre-link queue)",
                     job["job_id"], body.upload_job_id, body.mode)
            return job
        up = jobstore.get_job(body.upload_job_id)
        if up:
            document_id = up["document_id"]
    if document_id is None:
        from ..errors import AppError
        raise AppError("document_id 또는 upload_job_id 중 하나가 필요합니다.", message="요약할 대상을 확인해 주세요.")
    d = db.get_document(document_id)
    if not d:
        from ..errors import NotFound
        raise NotFound(f"document {document_id}")
    # 판정과 등록을 한 락 안에서 — 동시 POST가 둘 다 통과하던 중복을 원자적으로 막는다
    job, reused = jobstore.create_or_reuse(document_id, d["file_name"], body.mode, llm,
                                           request.app.state.ai, content_hash=d.get("content_hash"))
    if reused:   # 같은 문서·방식이 이미 돌고 있으면 새로 만들지 않고 그걸 돌려준다
        log.info("job %s document=%s mode=%s already active (reused)", job["job_id"], document_id, body.mode)
    else:
        log.info("job %s document=%s mode=%s queued (fresh)", job["job_id"], document_id, body.mode)
    return job


@router.get("/api/jobs", response_model=JobListResponse, summary="작업 목록 (대기열)")
def list_jobs():
    items, active = jobstore.list_jobs()
    return {"items": items, "total_active": active}


@router.get("/api/jobs/{job_id}", response_model=JobInfo, summary="작업 단건 조회")
def get_job(job_id: str):
    job = jobstore.get_job(job_id)
    if not job:
        from ..errors import NotFound
        raise NotFound(f"job {job_id}")
    return job


@router.delete("/api/jobs/{job_id}", summary="작업 취소 (프론트 타임아웃·사용자 취소)")
def cancel_job(job_id: str):
    """대기중이면 즉시 실패(CANCELLED)로 닫고, 실행중이면 다음 단계에서 멈춘다.
    이미 끝난 작업은 cancelled=false 로 돌려준다 (타임아웃 후 best-effort 호출용)."""
    from ..errors import NotFound
    if jobstore.get_job(job_id) is None:
        raise NotFound(f"job {job_id}")
    return {"cancelled": jobstore.cancel_job(job_id)}


@router.get("/api/documents/{doc_id}/active-job", response_model=JobInfo | None,
            summary="문서의 진행중 작업 (이어보기용)")
def active_job(doc_id: int, mode: str | None = None):
    if mode is not None and mode not in ("default", "sections"):
        from ..errors import AppError
        raise AppError(f"지원하지 않는 요약 방식: {mode}", message="요약 방식을 확인해 주세요.")
    return jobstore.active_for_document(doc_id, mode)


@router.get("/api/jobs/{job_id}/draft-tail", summary="따라가기용 최종 요약 꼬리 (새 글자만)")
def job_draft_tail(job_id: str, since: int = 0):
    """progress.draft 중 since 이후 추가분만 돌려준다. len 은 전체 길이.
    draft 가 잘려(since 가 범위를 벗어나면) 처음부터 다시 준다. done 이면 끝."""
    from ..errors import NotFound
    job = jobstore.get_job(job_id)
    if not job:
        raise NotFound(f"job {job_id}")
    draft = (job.get("progress") or {}).get("draft") or ""
    s = max(0, since)
    if s > len(draft):
        s = 0                                              # 잘림(DRAFT_MAX 윈도우)·재시작 → 처음부터
    return {"text": draft[s:], "len": len(draft),
            "done": job.get("status") in ("done", "failed")}


@router.websocket("/api/ws/jobs")
async def jobs_ws(ws: WebSocket):
    await ws.accept()
    subs_jobs: set[str] | None = None   # None = 전체
    subs_docs: set[int] | None = None
    last = ""

    async def recv_loop():
        nonlocal subs_jobs, subs_docs
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if isinstance(msg.get("subscribe"), list):
                    subs_jobs = {str(x) for x in msg["subscribe"]}
                if isinstance(msg.get("subscribe_doc"), list):
                    subs_docs = {int(x) for x in msg["subscribe_doc"] if str(x).lstrip("-").isdigit()}
                if msg.get("watch") == "all":
                    subs_jobs, subs_docs = None, None
        except WebSocketDisconnect:
            pass
        except Exception:
            log.debug("ws recv loop ended unexpectedly", exc_info=True)

    recv = asyncio.create_task(recv_loop())
    try:
        while True:
            if recv.done():
                break
            items, active = jobstore.list_jobs()
            if subs_jobs is not None or subs_docs is not None:
                items = [j for j in items
                         if (subs_jobs is not None and j["job_id"] in subs_jobs)
                         or (subs_docs is not None and j["document_id"] in subs_docs)]
            payload = json.dumps({"type": "jobs", "total_active": active, "jobs": items},
                                 ensure_ascii=False)
            if payload != last:
                try:
                    await ws.send_text(payload)
                except Exception:
                    log.debug("ws send failed — closing", exc_info=True)
                    break
                last = payload
            await asyncio.sleep(WS_BROADCAST_INTERVAL_S)
    finally:
        if not recv.done():
            recv.cancel()
        try:
            await ws.close()
        except Exception:
            log.debug("ws close failed", exc_info=True)
