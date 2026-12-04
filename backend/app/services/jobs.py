"""요약 작업 큐 (메모리 FIFO + 단일 워커 + 파이프라인 전역 직렬화).

정책: 파일 하나 통째(변환·인식·OCR·임베딩·요약)가 하나의 작업이며, 한 번에 한 파일만 돈다.
추출(요청·스트리밍 스레드)과 요약(워커 스레드·동기 IF-02 직접 호출)은 서로 겹치지 않고,
대기 작업은 큐 진입 순 FIFO 로 차례를 받는다 (요약 queued_at·추출 created_at).
단일 uvicorn 프로세스(기본 실행 방식) 기준이며, 재시작 내성은 목표가 아니다.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable

from ..errors import JobCancelled, JobTimeout
from ..policy import (
    PIPELINE_WAIT_POLL_S,
    WORKER_RETRY_SLEEP_S,
)
from ..policy import (
    job_timeout_s as _policy_job_timeout_s,
)
from ..policy import (
    supervisor_interval_s as _policy_supervisor_interval_s,
)

log = logging.getLogger("pdfbrief.jobs")

_job_lock = threading.Lock()
_jobs: dict[str, dict] = {}
_pending: queue.Queue = queue.Queue()
_worker_started = False
_worker_thread: threading.Thread | None = None   # 감시·재시작용 (죽으면 전부 대기만 남는다)
_supervisor_started = False
_external_active = 0  # 작업 레코드 없이 파이프라인을 점유중인 동기 호출 수 (IF-02 직접 호출용)
_cancelled: set[str] = set()  # 취소 요청된 작업 (워커·추출이 다음 단계 전에 멈춘다)

CANCELLED_ERROR = {"code": "CANCELLED", "msg_id": None,
                   "message": "작업이 취소되었습니다.", "detail": ""}
TIMEOUT_ERROR = {"code": "TIMEOUT", "msg_id": "MSG-04",
                 "message": "작업 제한 시간을 초과했습니다.", "detail": ""}

DEFAULT_JOB_TIMEOUT_S = _policy_job_timeout_s(None)  # 하위 호환 별칭 — 실제 기본값은 app.policy 가 소유


def _order_key(job: dict) -> float:
    """FIFO 순서 키: 요약(queued)은 워커 큐 진입 시각, 추출 대기는 업로드 도착 시각.
    큐에 다시 들어간 작업은 created_at 이 아니라 지금 들어온 순서로 따진다 —
    created_at 으로 따지면 워커가 꺼낸 head 와 큐 순서가 어긋나 영원히 교착된다.
"""
    if job["status"] == "queued":
        return job.get("queued_at") or job["created_at"]
    return job["created_at"]


def reset() -> None:
    """테스트용: 대기열과 작업 기록을 비운다 (실행 중인 워커는 둔다)."""
    global _external_active
    with _job_lock:
        _jobs.clear()
        _cancelled.clear()
        _external_active = 0
    while True:
        try:
            _pending.get_nowait()
        except queue.Empty:
            break


def acquire_pipeline() -> bool:
    """동기 호출(IF-02 직접 호출) 진입용: 파이프라인이 완전히 비었을 때만 True 와 함께
    점유 표시를 남긴다. 같은 락 안에서 판정+점유하므로 두 호출이 동시에 통과하지 않는다.
    반드시 release_pipeline() 과 짝지어 쓴다."""
    global _external_active
    with _job_lock:
        if _external_active > 0:
            return False
        if any(j["status"] in ("uploading", "extracting", "waiting", "queued", "running")
               for j in _jobs.values()):
            return False
        _external_active += 1
        return True


def release_pipeline() -> None:
    """acquire_pipeline() 으로 잡은 점유를 푼다 (finally 에서 호출).
    워커가 점유 해제 때 깨어나도록 깨움 신호도 넣는다."""
    global _external_active
    with _job_lock:
        _external_active = max(0, _external_active - 1)
    _pending.put(None)   # 깨움용 (워커는 큐 내용을 보지 않고 스캔한다)


def wait_acquire_pipeline(timeout_s: float | None = None) -> None:
    """파이프라인이 빌 때까지 기다렸다가 점유한다 (동기 IF-02 직접 호출용).
    timeout_s 가 있으면 그 안에 차례를 못 받으면 JobTimeout (작업 전체 기한)."""
    t0 = time.time()
    while not acquire_pipeline():
        if timeout_s is not None and time.time() - t0 > timeout_s:
            raise JobTimeout(f"pipeline acquire timeout ({timeout_s:.0f}s)")
        time.sleep(PIPELINE_WAIT_POLL_S)


def job_timeout_s(cfg: dict | None = None) -> float:
    """작업 전체 기한(초). 프론트 타이머의 주인이 아니라 서버 자신의 기한이다."""
    if cfg is None:
        from .. import config
        cfg = config.get()
    from .. import policy
    return policy.job_timeout_s(cfg)


def deadline_start(job: dict) -> float:
    """기한 측정 시작 시각: 차례를 받아 실행을 시작한 시각.
    대기 중엔 기한이 닳지 않는다 — 작업 하나당 타임아웃 하나."""
    return job.get("started_at") or job["created_at"]


def deadline_exceeded(job_id: str, timeout_s: float | None = None) -> bool:
    """작업 실행 기한 초과 여부. 대기 단계(waiting/queued)는 잴 것도 없이 False."""
    with _job_lock:
        job = _jobs.get(job_id)
        if not job:
            return False
        if job["status"] not in ("uploading", "extracting", "running"):
            return False
        start = deadline_start(job)
    if timeout_s is None:
        timeout_s = job_timeout_s()
    return time.time() - start > timeout_s


def stuck_timeout_s(cfg: dict | None = None) -> float:
    """진행 없음 감지 기한(초). 실행 단계에서 이 시간만큼 진행 알림이 없으면 멈춘 것으로 보고 닫는다.
    단일 단계 최장(요약 1회 호출 600초)보다 길게 잡아 정상 작업을 오탐하지 않는다."""
    if cfg is None:
        from .. import config
        cfg = config.get()
    from .. import policy
    return policy.stuck_timeout_s(cfg)


def _last_motion(job: dict) -> float:
    """마지막 진행 시각: 진행 알림 → 실행 시작 → 등록 순으로 폴백."""
    return job.get("progress_at") or job.get("started_at") or job["created_at"]


def is_stuck(job_id: str, timeout_s: float | None = None) -> bool:
    """멈춤 여부: 실행 단계(holder)인데 일정 시간 진행 알림이 없으면 True.
    대기 단계는 잴 것도 없이 False — 대기 자체는 타임아웃이 아니다."""
    with _job_lock:
        job = _jobs.get(job_id)
        if not job:
            return False
        if job["status"] not in ("uploading", "extracting", "running"):
            return False
        last = _last_motion(job)
    if timeout_s is None:
        timeout_s = stuck_timeout_s()
    return time.time() - last > timeout_s


def is_cancelled(job_id: str) -> bool:
    """취소 요청 여부 (워커·추출·대기 루프가 다음 단계 전에 확인)."""
    with _job_lock:
        return job_id in _cancelled


def cancel_job(job_id: str) -> bool:
    """작업 취소: 대기중이면 즉시 실패로 닫고, 실행중이면 다음 단계에서 멈춘다.
    이미 끝난 작업·없는 작업은 False."""
    with _job_lock:
        job = _jobs.get(job_id)
        if not job:
            return False
        if job["status"] in ("done", "failed"):
            return False
        _cancelled.add(job_id)
        job.update(status="failed", finished_at=time.time(), error=dict(CANCELLED_ERROR))
    fail_dependents(job_id, CANCELLED_ERROR)   # 딸린 사전 등록 요약도 함께 닫는다
    return True


def _public(job: dict) -> dict:
    return {k: job.get(k) for k in (
        "job_id", "document_id", "file_name", "content_hash", "mode", "llm", "status",
        "progress", "result", "error", "created_at", "queued_at", "started_at", "finished_at")}


ACTIVE = ("uploading", "extracting", "waiting", "queued", "running")
EXTRACT_ACTIVE = ("uploading", "extracting")


def create_upload_job(file_name: str, ai, content_hash: str | None = None, mode: str = "default",
                      file_path: str | None = None, kind: str | None = None, image_ocr: bool | None = None) -> dict:
    """IF-01 접수 시 등록 (문서 ID는 추출 완료 후 연결). 모드는 접수 때 정해진다.
    파이프라인에 뭐라도 있으면 waiting 으로 두어 FIFO 순서를 지킨다 (한 번에 한 파일).
    file_path/kind/image_ocr: 워커가 추출할 때 쓴다 (202 즉시 반환 뒤 백그라운드에서 처리)."""
    job_id = uuid.uuid4().hex[:12]
    now = time.time()
    with _job_lock:
        blocked = any(j["status"] in ("uploading", "extracting", "waiting", "queued", "running")
                      for j in _jobs.values())
        initial = "waiting" if blocked else "uploading"
        job = {
            "job_id": job_id,
            "document_id": None,
            "file_name": file_name,   # 표시용 (식별에 쓰지 않음)
            "content_hash": content_hash,
            "mode": mode,             # 접수 때 확정 — 추출 완료 후 이 방식으로 바로 요약까지 간다
            "llm": "local",
            "status": initial,
            "progress": {"stage": initial},
            "result": None,
            "error": None,
            "created_at": now,
            "started_at": now,
            "finished_at": None,
            "ai": ai,
            "file_path": file_path,   # 내부용 (API 미노출): 워커가 읽을 업로드 파일
            "kind": kind,
            "image_ocr": image_ocr,
            "auto": True,             # 접수 자동 등록분 (auto_queue=false 면 추출까지만 하고 멈춘다)
        }
        _jobs[job_id] = job
    _pending.put(job_id)   # 워커 깨움 (스캔해서 순서대로 처리)
    _ensure_worker()
    return _public(job)


def _reap_stale_holders() -> list[str]:
    """기한을 넘긴 채 멈춘 holder(uploading/extracting/running)를 실패로 닫는다.
    진행 콜백이 오지 않아 deadline 검사를 못 받는 멈춤도 다음 차례잡기 때 회수한다 —
    전부 대기만 하고 아무것도 진행 안 되는 stall 을 원천 차단한다."""
    # deadline_exceeded() 는 내부에서 락을 잡으므로 바깥 락 안에서는 호출 금지 (교착).
    # 후보만 추려 두고 판정은 락 밖에서 한다 — 마무리는 fail_job 의 done/failed 가드로 안전하다.
    with _job_lock:
        cands = [j["job_id"] for j in _jobs.values()
                 if j["status"] in ("uploading", "extracting", "running")]
    reaped: list[str] = []
    for job_id in cands:
        if deadline_exceeded(job_id):
            reason = "timeout"
        elif is_stuck(job_id):
            reason = "no-progress"
        else:
            continue
        with _job_lock:   # 그 사이 끝났으면 건드리지 않는다 (경합)
            job = _jobs.get(job_id)
            if not job or job["status"] not in ("uploading", "extracting", "running"):
                continue
        log.warning("job %s stalled in %s (%s) — closing as TIMEOUT so the queue keeps moving",
                    job_id, job["status"], reason)
        fail_job(job_id, dict(TIMEOUT_ERROR))
        fail_dependents(job_id, dict(TIMEOUT_ERROR))
        reaped.append(job_id)
    return reaped


def _take_next() -> str | None:
    """워커가 다음으로 처리할 작업 1건 (FIFO 순). 없거나 파이프라인이 차 있으면 None.
    차례를 받은 것으로 보고 started_at 을 지금으로 찍는다 — 대기 시간은 기한에 안 들어간다."""
    _reap_stale_holders()
    with _job_lock:
        if _external_active > 0:
            return None
        cands = [j for j in _jobs.values()
                 if j["status"] in ("uploading", "queued")
                 or (j["status"] == "waiting" and not j.get("upload_job_id"))]
        # upload_job_id 가 붙은 waiting(사전 등록 요약)은 문서 연결 전이라 워커가 직접 집지 않는다 —
        # link_document 가 queued 로 풀어 준 뒤에 차례를 받는다.
        if not cands:
            return None
        cands.sort(key=_order_key)
        job = cands[0]
        for j in _jobs.values():
            if j["job_id"] == job["job_id"]:
                continue
            if j["status"] in ("uploading", "extracting", "running"):
                return None   # 파이프라인 holder 가 있음 — 먼저 온 순서라도 차례를 못 받는다
        job["started_at"] = time.time()
        if job["status"] == "waiting":
            job["status"] = "uploading"
            job["progress"] = {"stage": "uploading"}
        return job["job_id"]


def auto_queue_enabled(cfg: dict | None = None) -> bool:
    """업로드한 작업을 추출 뒤 바로 요약까지 이을지 (기본 켬).
    끄면 추출 완료(extracted)에서 멈춘다 — 테스트 결정성·긴급 정지용."""
    if cfg is None:
        from .. import config
        cfg = config.get()
    try:
        return bool((cfg.get("jobs") or {}).get("auto_queue", True))
    except (TypeError, AttributeError):
        return True


def create_or_reuse(document_id: int, file_name: str, mode: str, llm: str, ai,
                   content_hash: str | None = None) -> tuple[dict, bool]:
    """같은 문서·방식 진행중(extracting/queued/running)이 있으면 이어쓰고, 없으면 새로 등록한다.
    판정과 등록을 한 락 안에서 — find 후 create 사이 락이 풀려 동시 POST가 둘 다 통과하던 중복을 막는다.
    (True, job)면 이어쓰기, (False, job)면 새 등록."""
    now = time.time()
    with _job_lock:
        cands = [j for j in _jobs.values()
                 if j["document_id"] == document_id and j["mode"] == mode
                 and j["status"] in ("extracting", "extracted", "queued", "running")]
        if cands:
            # 요약 직전(extracting/extracted, 문서 연결됨)도 포함 — 추출 완료·워커 기동 사이 찰나의
            # 등록이 새 작업을 만들면 같은 문서·방식 요약이 2개 돌아 화면이 엇갈린다
            cands.sort(key=lambda j: j["created_at"])
            found = _jobs.get(cands[0]["job_id"])
            if found is not None:
                return _public(found), True
        job_id = uuid.uuid4().hex[:12]
        job = {
            "job_id": job_id,
            "document_id": document_id,
            "file_name": file_name,
            "content_hash": content_hash,   # 기록용 (판정에 쓰지 않음, UUID 통일)
            "mode": mode,
            "llm": llm,
            "status": "queued",
            "queued_at": now,   # 요약 FIFO 기준 (워커 큐 진입 시각 — created_at 은 파이프라인 시작 시각)
            "progress": None,
            "result": None,
            "error": None,
            "created_at": now,
            "started_at": None,
            "finished_at": None,
            "ai": ai,  # 워커가 요약에 사용 (LocalAI 내부 lock 으로 직렬화)
        }
        _jobs[job_id] = job
    _pending.put(job_id)
    _ensure_worker()
    return _public(job), False


def update_progress(job_id: str, progress: dict) -> None:
    """진행률 갱신. 아직 uploading 이면 extracting 으로도 넘긴다 (첫 이벤트가 오면 추출 시작된 것)."""
    with _job_lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job["progress"] = progress
        job["progress_at"] = time.time()   # 멈춤 감지 기준 (진행 알림이 오면 갱신)
        if job["status"] == "uploading":
            job["status"] = "extracting"


def link_document(job_id: str, document_id: int, file_name: str) -> None:
    """추출 완료: 문서와 연결한다. 워커가 같은 레코드로 바로 요약 단계로 넘어간다.
    이 업로드를 기다리던 사전 등록 요약이 있으면 함께 문서에 연결하고 요약 대기열로 푼다
    (queued_at 은 건드리지 않는다 — 누른 시각 기준 FIFO 가 공정하므로).
    같은 방식 사전 예약이 있으면 그쪽이 요약까지 가고, 업로드 본편의 자동 실행은 끈다 (2건 방지)."""
    _set(job_id, document_id=document_id, file_name=file_name, status="extracted",
         progress={"stage": "extracted"})
    with _job_lock:
        up = _jobs.get(job_id)
        for j in _jobs.values():
            if j.get("upload_job_id") == job_id and j["status"] == "waiting":
                j["document_id"] = document_id
                j["status"] = "queued"
                j["progress"] = {"stage": "queued"}
                if up is not None and j.get("mode") == up.get("mode"):
                    up["auto"] = False


def create_awaiting_upload(upload_job_id: str, mode: str, llm: str) -> dict | None:
    """업로드 완료 전 요약 예약 (문서 번호 없이 대기열에 미리 올린다).
    업로드 레코드에서 파일명·해시·ai 를 물려받고, 추출이 끝나면 link_document 가 문서번호를 채워 queued 로 푼다.
    대상이 없거나 이미 연결됐으면 None (호출자가 일반 경로로 처리)."""
    with _job_lock:
        up = _jobs.get(upload_job_id)
        if not up or up["document_id"] is not None or up["status"] not in ("uploading", "extracting", "waiting"):
            return None
        for j in _jobs.values():   # 연타 중복 방지: 같은 업로드·방식 예약이 있으면 새로 만들지 않고 재사용
            if j.get("upload_job_id") == upload_job_id and j["mode"] == mode and j["status"] == "waiting":
                return _public(j)
        job_id = uuid.uuid4().hex[:12]
        now = time.time()
        job = {
            "job_id": job_id,
            "document_id": None,   # link 때 채운다
            "upload_job_id": upload_job_id,
            "file_name": up["file_name"],
            "content_hash": up.get("content_hash"),
            "mode": mode,
            "llm": llm,
            "status": "waiting",   # 대기열 표시용. 워커는 upload_job_id 가 붙은 waiting 은 직접 집지 않는다
            "progress": {"stage": "waiting"},
            "result": None,
            "error": None,
            "created_at": now,     # FIFO는 누른 시각 기준
            "queued_at": None,
            "started_at": None,
            "finished_at": None,
            "ai": up.get("ai"),
        }
        _jobs[job_id] = job
    # 깨움 불필요: link 때 워커가 이미 돌고 있어 다음 스캔에서 집는다.
    # _ensure_worker 도 생략 (업로드 접수 때 이미 켜져 있다).
    return _public(job)


def fail_job(job_id: str, error: dict) -> None:
    _set(job_id, status="failed", finished_at=time.time(), error=error)


def fail_dependents(job_id: str, error: dict) -> int:
    """업로드가 끝나기 전에 죽으면 딸린 사전 등록 요약도 함께 실패로 닫는다 (고아 방지)."""
    with _job_lock:
        targets = [j["job_id"] for j in _jobs.values()
                   if j.get("upload_job_id") == job_id and j["status"] == "waiting"]
    n = 0
    for jid in targets:
        _set(jid, status="failed", finished_at=time.time(), error=dict(error))
        n += 1
    return n


def get_job(job_id: str) -> dict | None:
    with _job_lock:
        job = _jobs.get(job_id)
        return _public(job) if job else None


def _peek(job_id: str) -> dict | None:
    """내부 레코드 직접 조회 (워커·라우터의 백그라운드 경로용 — file_path·ai 등 내부 필드 접근).
    API 에는 _public 으로만 노출한다. 호출자가 바꾸지 않는다 (바꿀 땐 _set)."""
    with _job_lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def list_jobs(limit_recent: int = 20) -> tuple[list[dict], int]:
    """활성(uploading/extracting/queued/running) + 추출만 된 것 + 최근 완료/실패 N건."""
    with _job_lock:
        jobs = list(_jobs.values())
    active = [j for j in jobs if j["status"] in ACTIVE]
    waiting = [j for j in jobs if j["status"] == "extracted"]
    recent = [j for j in jobs if j["status"] in ("done", "failed")]
    active.sort(key=lambda j: j["created_at"])
    waiting.sort(key=lambda j: j["created_at"], reverse=True)
    recent.sort(key=lambda j: j["finished_at"] or 0, reverse=True)
    items = [_public(j) for j in active + waiting + recent[:limit_recent]]
    return items, len(active)


def active_for_document(document_id: int, mode: str | None = None) -> dict | None:
    """그 문서의 진행중(extracting/queued/running) 작업 1건 (가장 먼저 만든 것).
    mode 를 주면 그 방식만 본다 — 기본·구간별이 같은 문서에서 나란히 돌 때
    다른 방식 화면이 남의 작업을 따라가 같은 화면을 보여주는 오염 방지."""
    with _job_lock:
        cands = [j for j in _jobs.values()
                 if j["document_id"] == document_id and j["status"] in ("extracting", "queued", "running")
                 and (mode is None or j.get("mode") == mode)]
    if not cands:
        return None
    cands.sort(key=lambda j: j["created_at"])
    return _public(cands[0])


def _set(job_id: str, **fields) -> None:
    with _job_lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job.update(fields)


DRAFT_MAX = 20000                       # 생성 중 최종 요약 글을 쌓는 최대 글자 (WS 스냅샷 크기 제한)


def _progress_cb(job_id: str) -> Callable[[dict], None]:
    """summarize() 진행 알림 → 작업 progress (WS 스냅샷으로 화면에 감).
    알림 형식은 IF-02 ?stream=1 과 같다: {"step": "note"|"section"|"final", "page", "pages", "title"?, "delta"?}.
    최종 단계의 delta(생성 중인 JSON 조각)는 progress["draft"] 에 이어 붙이고, delta 없는 final(시도 시작)은 draft 를 비운다."""
    def _cb(p: dict) -> None:
        if is_cancelled(job_id):
            raise JobCancelled(f"job {job_id} cancelled during summarize")
        if deadline_exceeded(job_id):
            raise JobTimeout(f"job {job_id} exceeded job timeout during summarize")
        with _job_lock:
            job = _jobs.get(job_id)
            draft = ((job or {}).get("progress") or {}).get("draft", "") if job else ""
        step = p.get("step")
        cur = {"stage": "summarizing", "step": step, "page": p.get("page", 0), "pages": p.get("pages", 0)}
        if p.get("title"):
            cur["title"] = p["title"]
        if step == "final":
            cur["draft"] = (draft + p["delta"])[-DRAFT_MAX:] if "delta" in p else ""
        _set(job_id, progress=cur, progress_at=time.time())   # 멈춤 감지 기준
    return _cb


def _ensure_worker() -> None:
    """워커가 살아 있으면 그대로, 죽어 있으면 다시 살린다 (다음 등록 때 되살아남)."""
    global _worker_started, _worker_thread
    with _job_lock:
        if _worker_started and _worker_thread is not None and _worker_thread.is_alive():
            return
        _worker_started = True
    t = threading.Thread(target=_worker_loop, daemon=True, name="summary-jobs")
    with _job_lock:
        _worker_thread = t
    t.start()
    _ensure_supervisor()


def _ensure_supervisor() -> None:
    """워커 감시 스레드 1회 기동 (죽은 워커 재시작 + 대기열 깨움, 30초 간격)."""
    global _supervisor_started
    with _job_lock:
        if _supervisor_started:
            return
        _supervisor_started = True
    t = threading.Thread(target=_supervisor_loop, daemon=True, name="summary-jobs-watch")
    t.start()


def _supervise_once() -> str:
    """감시 1회: 죽은 워커를 살리고 대기열을 깨워 차례잡기+회수를 돌린다.
    반환: "restarted" (워커를 살림) 또는 "ok"."""
    global _worker_started
    with _job_lock:
        alive = _worker_thread is not None and _worker_thread.is_alive()
        started = _worker_started
    if started and not alive:
        log.warning("worker thread dead with jobs waiting — restarting")
        with _job_lock:
            _worker_started = False
        _ensure_worker()
        return "restarted"
    _pending.put(None)   # 잠든 워커를 깨운다 (스냅샷 불변이면 WS 무전송 — 부하 없음)
    return "ok"


def _supervisor_loop() -> None:
    from .. import config as _config

    while True:
        try:
            time.sleep(_policy_supervisor_interval_s(_config.get()))
            _supervise_once()
        except Exception:
            log.exception("supervisor loop error — continuing")


def _run_extract(job_id: str) -> Callable[[], int]:
    """추출 단계 실행자를 만든다 (실제 실행은 워커가 호출).
    라우터(documents.run_upload_job)에 위임 — 여기서 직접 import 하면 순환 참조가 생긴다."""
    from ..routers import documents as _documents
    return lambda: _documents.run_upload_job(job_id)


def _worker_loop() -> None:
    # 무거운 import 는 워커 시작 시 (순환 import 방지)
    from .. import config, db
    from ..services import search, summarize

    while True:
        _pending.get()   # 깨움 신호 (어느 작업인지는 스캔해서 정한다 — FIFO)
        while True:
            try:
                job_id = _take_next()
            except Exception:
                # 차례잡기가 죽으면 워커 스레드가 죽고 전부 대기만 남는다 — 실패해도 계속 간다
                log.exception("worker: scheduling failed, continuing")
                time.sleep(WORKER_RETRY_SLEEP_S)
                continue
            if job_id is None:
                break   # 할 일 없음 (동기 직접호출 점유중이면 release 때 다시 깸)
            with _job_lock:
                job = _jobs.get(job_id)
            if not job or is_cancelled(job_id):
                if job:
                    _set(job_id, status="failed", finished_at=time.time(), error=dict(CANCELLED_ERROR))
                continue
            if job["document_id"] is None:
                # 업로드 작업: 추출부터 한다 (동일 스레드·동일 레코드)
                try:
                    _run_extract(job_id)()
                except JobCancelled:
                    _set(job_id, status="failed", finished_at=time.time(), error=dict(CANCELLED_ERROR))
                    fail_dependents(job_id, CANCELLED_ERROR)   # 딸린 사전 등록 요약도 함께 닫는다
                    continue
                except JobTimeout:
                    _set(job_id, status="failed", finished_at=time.time(), error=dict(TIMEOUT_ERROR))
                    fail_dependents(job_id, TIMEOUT_ERROR)
                    continue
                except Exception as e:  # AppError 는 payload 로, 그 외는 INTERNAL 로
                    from ..errors import AppError
                    if isinstance(e, AppError):
                        err = e.payload()["error"]
                    else:
                        err = {"code": "INTERNAL", "msg_id": None,
                               "message": "서버 내부 오류가 발생했습니다.", "detail": str(e)[:300]}
                    _set(job_id, status="failed", finished_at=time.time(), error=err)
                    fail_dependents(job_id, err)
                    continue
                with _job_lock:
                    job = _jobs.get(job_id)
                if not job or is_cancelled(job_id):
                    if job:
                        _set(job_id, status="failed", finished_at=time.time(), error=dict(CANCELLED_ERROR))
                    continue
                if job.get("auto") and not auto_queue_enabled():
                    continue   # 접수 자동 등록이 꺼짐: 추출까지만 하고 요약은 다음 기회에
            with _job_lock:
                job = _jobs.get(job_id)
            if not job or is_cancelled(job_id):
                if job:
                    _set(job_id, status="failed", finished_at=time.time(), error=dict(CANCELLED_ERROR))
                continue
            _set(job_id, status="running", progress={"stage": "summarizing"})
            try:
                cfg = config.get()
                pages = db.get_pages(job["document_id"])
                summary, keywords, model, took = summarize.summarize(
                    pages, job["llm"], job["ai"], cfg, mode=job["mode"],
                    on_progress=_progress_cb(job_id))
                if is_cancelled(job_id):   # 요약은 끝났지만 그 사이 취소됨 → 저장하지 않고 닫는다
                    raise JobCancelled(f"job {job_id} cancelled after summarize")
                db.save_summary(job["document_id"], summary, keywords, job["llm"], model, round(took, 2))
                try:
                    search.index_safely(job["document_id"], job["ai"], cfg)
                except Exception:
                    # index_safely 는 내부를 이미 기록하고 넘긴다 — 여기서는 색인 스킵 사실만 남긴다
                    log.warning("job %s: index skipped after summarize", job_id, exc_info=True)
                _set(job_id, status="done", finished_at=time.time(),
                     progress={"stage": "done"},
                     result={"document_id": job["document_id"], "summary": summary,
                             "keywords": keywords, "llm": job["llm"],
                             "llm_model": model, "elapsed_s": round(took, 2)})
            except JobCancelled:
                _set(job_id, status="failed", finished_at=time.time(), error=dict(CANCELLED_ERROR))
            except JobTimeout:
                _set(job_id, status="failed", finished_at=time.time(), error=dict(TIMEOUT_ERROR))
            except Exception as e:  # AppError 는 payload 로, 그 외는 INTERNAL 로
                from ..errors import AppError
                if isinstance(e, AppError):
                    err = e.payload()["error"]
                else:
                    err = {"code": "INTERNAL", "msg_id": None,
                           "message": "서버 내부 오류가 발생했습니다.", "detail": str(e)[:300]}
                _set(job_id, status="failed", finished_at=time.time(), error=err)
