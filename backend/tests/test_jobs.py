"""요약 작업 큐 + WS 테스트 (WCS 대기열·이어보기 기반)."""
from __future__ import annotations

import time

from conftest import upload


def _wait_done(client, job_id, timeout=30):
    for _ in range(int(timeout * 2)):
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.5)
    raise AssertionError(f"job {job_id} not finished")


def test_upload_progress_flips_status_to_extracting():
    """진행 이벤트가 오면 uploading → extracting 으로 넘어간다 (알약에 변환중 등이 뜨는 조건)."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기 (백그라운드 처리와 경합 방지)
        created = jobstore.create_upload_job("r.pdf", ai=None)
        jobstore._set(created["job_id"], status="uploading", progress={"stage": "uploading"})
        assert created["status"] in ("uploading", "waiting")
        jobstore.update_progress(created["job_id"], {"stage": "extracting", "step": "convert"})
        got = jobstore.get_job(created["job_id"])
        assert got["status"] == "extracting", got
        assert got["progress"]["step"] == "convert", got
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_job_lifecycle(client, digital_pdf):
    doc = upload(client, digital_pdf, "r.pdf").json()["document_id"]
    r = client.post("/api/jobs", json={"document_id": doc})
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    assert r.json()["status"] in ("queued", "running", "done")
    j = _wait_done(client, job_id)
    assert j["status"] == "done", j
    assert j["result"]["summary"]["overview"]
    # 완료 후 IF-04 상세와 같은 요약이 저장됨
    detail = client.get(f"/api/documents/{doc}").json()
    assert detail["summary"]["overview"] == j["result"]["summary"]["overview"]


def test_job_list_and_active_for_document(client, digital_pdf):
    doc = upload(client, digital_pdf, "r.pdf").json()["document_id"]
    r = client.post("/api/jobs", json={"document_id": doc, "mode": "sections"})
    assert r.status_code == 200, r.text
    lst = client.get("/api/jobs").json()
    assert lst["total_active"] >= 0
    assert any(i["job_id"] == r.json()["job_id"] for i in lst["items"])
    act = client.get(f"/api/documents/{doc}/active-job").json()
    assert act is None or act["document_id"] == doc  # 끝나면 None, 진행중이면 해당 문서
    _wait_done(client, r.json()["job_id"])
    assert client.get(f"/api/documents/{doc}/active-job").json() is None


def test_active_for_document_filters_by_mode():
    """같은 문서에 기본·구간별이 나란히 있으면 mode 지정 조회는 그 방식만 돌려준다 (DB 불필요).
    화면이 남의 방식 작업을 따라가 같은 화면을 보여주던 오염의 서버 쪽 고리."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기 (등록 직후 요약 실행 방지)
        a, reused_a = jobstore.create_or_reuse(9991, "r.pdf", "default", "local", None)
        b, reused_b = jobstore.create_or_reuse(9991, "r.pdf", "sections", "local", None)
        assert not reused_a and not reused_b and a["job_id"] != b["job_id"]
        assert jobstore.active_for_document(9991)["job_id"] == a["job_id"]  # 미지정 = 가장 먼저 만든 것
        assert jobstore.active_for_document(9991, "default")["job_id"] == a["job_id"]
        assert jobstore.active_for_document(9991, "sections")["job_id"] == b["job_id"]
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_create_or_reuse_joins_extracted_upload():
    """추출 완료(extracted) 직후 등록해도 새 요약 작업을 만들지 않고 이어쓴다 (DB 불필요).
    안 그러면 자동 요약 + 명시적 요약이 같은 문서·방식으로 2개 돌아 화면이 엇갈린다."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기
        up = jobstore.create_upload_job("r.pdf", ai=None, mode="sections")
        jobstore._set(up["job_id"], status="extracted", document_id=4242)
        reused, reused_flag = jobstore.create_or_reuse(4242, "r.pdf", "sections", "local", None)
        assert reused_flag is True
        assert reused["job_id"] == up["job_id"]
        fresh, fresh_flag = jobstore.create_or_reuse(4242, "r.pdf", "default", "local", None)
        assert fresh_flag is False   # 다른 방식은 따로 등록
        assert fresh["job_id"] != up["job_id"]
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_job_404(client):
    assert client.post("/api/jobs", json={"document_id": 999999}).status_code == 404
    assert client.get("/api/jobs/nonexistent").status_code == 404
    assert client.get("/api/jobs/nonexistent/draft-tail").status_code == 404


def test_draft_tail_returns_only_new_text():
    """꼬리 API: since 이후 글자만 + 전체 길이. 범위 밖이면 처음부터."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        jid = jobstore.create_upload_job("r.pdf", ai=None)["job_id"]
        from app.routers.jobs import job_draft_tail
        assert job_draft_tail(jid) == {"text": "", "len": 0, "done": False}
        cb = jobstore._progress_cb(jid)
        cb({"step": "final", "page": 0, "pages": 0, "delta": '{"overview": "가'})
        cb({"step": "final", "page": 0, "pages": 0, "delta": '나"'})
        got = job_draft_tail(jid, since=0)
        assert got == {"text": '{"overview": "가나"', "len": 17, "done": False}
        assert job_draft_tail(jid, since=17) == {"text": "", "len": 17, "done": False}
        assert job_draft_tail(jid, since=5) == {"text": 'rview": "가나"', "len": 17, "done": False}
        cb({"step": "final", "page": 0, "pages": 0})            # 재시작 → 비움
        full = job_draft_tail(jid, since=17)                    # 범위 밖 → 처음부터(빈 글)
        assert full == {"text": "", "len": 0, "done": False}
        jobstore._set(jid, status="done")
        assert job_draft_tail(jid)["done"] is True
    finally:
        jobstore.reset()


def _put_record(job_id, status, created_at, document_id=1, queued_at=None, mode="default"):
    """워커와 무관하게 레코드만 직접 넣는다 (게이트 판정 단위 테스트용)."""
    from app.services import jobs as jobstore
    with jobstore._job_lock:
        rec = {
            "job_id": job_id, "document_id": document_id, "file_name": "a.pdf",
            "mode": mode, "llm": "local", "status": status, "progress": None,
            "result": None, "error": None, "created_at": created_at,
            "started_at": None, "finished_at": None, "ai": None,
        }
        if queued_at is not None:
            rec["queued_at"] = queued_at
        jobstore._jobs[job_id] = rec


def test_take_next_is_fifo_and_respects_turn():
    """워커 차례잡기: 먼저 온 순서대로 한 건씩, 동기 직접호출 점유중엔 멈춘다.
    차례를 받으면 started_at 이 지금으로 찍힌다 (대기 시간은 기한에 안 들어감)."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("s1", "queued", 100.0, queued_at=100.0)
        _put_record("e1", "waiting", 200.0, document_id=None)
        assert jobstore._take_next() == "s1"     # 먼저 온 요약부터
        jobstore._set("s1", status="done", finished_at=300.0)
        assert jobstore._take_next() == "e1"     # 다음은 추출 대기
        got = jobstore.get_job("e1")
        assert got["status"] == "uploading" and got["started_at"] > time.time() - 5
    finally:
        jobstore.reset()
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True
        _put_record("w1", "waiting", 1.0, document_id=None)
        assert jobstore._take_next() is None     # 점유중엔 워커가 쉬고 release 때 깨어남
    finally:
        jobstore.release_pipeline()
        jobstore.reset()


def test_acquire_pipeline_exclusive():
    """동기 호출 점유는 배타적: 점유중에는 다른 진입이 막히고, 풀리면 다시 된다."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True
        assert jobstore.acquire_pipeline() is False
        _put_record("e1", "uploading", 1.0, document_id=None)
        assert jobstore._take_next() is None     # 워커도 점유중엔 멈춤
        jobstore.release_pipeline()
        jobstore._set("e1", status="done", finished_at=2.0)
        assert jobstore.acquire_pipeline() is True
        jobstore.release_pipeline()
    finally:
        jobstore.reset()


def test_upload_registers_job_and_auto_queues_summary(make_client, digital_pdf):
    """IF-01 등록 시 intake 모드로 요약까지 자동 등록된다 (별도 POST /api/jobs 불필요).
    요약 요청이 오면 같은 레코드를 이어받는다."""
    with make_client(patch={"jobs": {"auto_queue": True}}) as client:
        up = upload(client, digital_pdf, "r.pdf").json()
        doc = up["document_id"]
        items = client.get("/api/jobs").json()["items"]
        tracked = [j for j in items if j["document_id"] == doc]
        assert tracked and tracked[0]["status"] in ("queued", "running", "done"), tracked
        assert tracked[0]["mode"] == "default"                  # 접수 때 확정한 방식
        r = client.post("/api/jobs", json={"document_id": doc})
        assert r.status_code == 200, r.text
        j = _wait_done(client, r.json()["job_id"])
        assert j["status"] == "done" and j["result"]["summary"]["overview"], j


def test_jobs_poll_sees_created_job(client, digital_pdf):
    doc = upload(client, digital_pdf, "r.pdf").json()["document_id"]
    created = client.post("/api/jobs", json={"document_id": doc}).json()
    assert created["job_id"]
    lst = client.get("/api/jobs").json()
    assert any(i["job_id"] == created["job_id"] for i in lst["items"])
    _wait_done(client, created["job_id"])


def test_jobs_ws_snapshot(client, digital_pdf):
    doc = upload(client, digital_pdf, "r.pdf").json()["document_id"]
    created = client.post("/api/jobs", json={"document_id": doc}).json()
    with client.websocket_connect("/api/ws/jobs") as ws:
        ws.send_text('{"watch": "all"}')
        got = None
        for _ in range(20):
            msg = ws.receive_text()
            import json as _json
            data = _json.loads(msg)
            if any(j["job_id"] == created["job_id"] for j in data["jobs"]):
                got = data
                break
        assert got is not None, "WS 스냅샷에 등록한 작업이 보여야 함"
    _wait_done(client, created["job_id"])


def test_create_upload_job_carries_content_hash():
    """접수 때 내용 해시를 기록하고 API 로 노출한다 (기록용 — 판정에 쓰지 않음)."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        a = jobstore.create_upload_job("다른이름.pdf", ai=None, content_hash="h1")
        assert a["content_hash"] == "h1"
        assert jobstore.get_job(a["job_id"])["content_hash"] == "h1"
    finally:
        jobstore.reset()


def test_job_timeout_s_reads_config():
    """작업 전체 기한은 설정값 (서버 소유). 없으면 기본값."""
    from app.services import jobs as jobstore
    assert jobstore.job_timeout_s({"jobs": {"timeout_s": 5}}) == 5
    assert jobstore.job_timeout_s({}) == jobstore.DEFAULT_JOB_TIMEOUT_S
    assert jobstore.job_timeout_s(None) >= 1   # 실제 설정 로딩도 동작


def test_deadline_is_single_per_job_from_turn_start():
    """작업 하나당 타임아웃 하나: 대기 중엔 잴 것도 없이 False, 차례 받은 뒤부터 잰다."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("w", "queued", time.time() - 8000, queued_at=time.time() - 8000)
        assert jobstore.deadline_exceeded("w", timeout_s=7200) is False   # 오래 기다려도 시작 전엔 안 잰다
        _put_record("r", "running", time.time() - 8000)
        jobstore._set("r", started_at=time.time() - 8000)                # 8000초째 돌고 있음
        assert jobstore.deadline_exceeded("r", timeout_s=7200) is True
        jobstore._set("r", started_at=time.time())                       # 차례를 방금 받음
        assert jobstore.deadline_exceeded("r", timeout_s=7200) is False
        assert jobstore.deadline_exceeded("nope") is False
    finally:
        jobstore.reset()


def test_take_next_starts_clock_on_turn():
    """차례를 받으면 실행 기한이 그때부터 잰다 — 오래 기다린 작업이 시작하자마자 잘리지 않는다."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("r1", "running", time.time() - 8000)
        jobstore._set("r1", started_at=time.time())   # 차례 받은 건 지금
        assert jobstore.deadline_exceeded("r1", timeout_s=7200) is False
        _put_record("w1", "waiting", time.time() - 8000, document_id=None)
        assert jobstore._take_next() is None          # running 이 막음
        jobstore._set("r1", status="done", finished_at=time.time())
        assert jobstore._take_next() == "w1"          # 차례 받음
        got = jobstore.get_job("w1")
        assert got["status"] == "uploading"
        assert got["started_at"] and got["started_at"] > time.time() - 5   # 실행 기한 리셋됨
        assert jobstore.deadline_exceeded("w1", timeout_s=7200) is False
    finally:
        jobstore.reset()


def test_take_next_ignores_wait_age_but_progress_enforces_deadline():
    """오래 기다린 대기도 차례가 오면 그대로 진행한다 (대기 시간은 기한에 안 들어감).
    실행 중 진행 콜백에서만 기한을 잰다."""
    import time
    import pytest
    from app.errors import JobTimeout
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("w1", "queued", time.time() - 8000, queued_at=time.time() - 8000)
        assert jobstore._take_next() == "w1"          # 기다린 시간과 무관하게 차례 받음
        # 실행 중 진행 콜백에서만 기한을 잰다
        jobstore._set("w1", status="running", started_at=time.time() - 8000)
        with pytest.raises(JobTimeout):
            jobstore._progress_cb("w1")({"step": "note", "page": 1, "pages": 2})
    finally:
        jobstore.reset()


def test_wait_acquire_pipeline_timeout():
    """동기 직접호출도 기한 안에 차례를 못 받으면 JobTimeout."""
    import pytest
    from app.errors import JobTimeout
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("block", "running", 1.0)
        with pytest.raises(JobTimeout):
            jobstore.wait_acquire_pipeline(timeout_s=0)
    finally:
        jobstore.reset()


def test_cancel_marks_failed_and_stops_wait_and_progress():
    """취소: 대기 루프·진행 콜백이 다음 단계에서 멈춘다."""
    import pytest
    from app.errors import JobCancelled
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.cancel_job("nope") is False
        _put_record("d1", "done", 1.0)
        assert jobstore.cancel_job("d1") is False        # 끝난 작업은 취소 불가
        _put_record("q1", "queued", 1.0, queued_at=1.0)
        assert jobstore.cancel_job("q1") is True
        got = jobstore.get_job("q1")
        assert got["status"] == "failed" and got["error"]["code"] == "CANCELLED"
        with pytest.raises(JobCancelled):
            jobstore._progress_cb("q1")({"step": "note", "page": 1, "pages": 2})
    finally:
        jobstore.reset()


def test_summary_progress_and_draft_in_job():
    """sud-ws × main 병합 (D24): 요약 진행은 IF-02 ?stream=1 과 같은 형식으로 작업에 기록되고,
    최종 단계 조각(delta)은 progress.draft 에 쌓였다가 다시 시도(delta 없는 final)하면 비워진다."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        jid = jobstore.create_upload_job("r.pdf", ai=None)["job_id"]
        cb = jobstore._progress_cb(jid)
        cb({"step": "section", "page": 2, "pages": 5, "title": "시스템 구성"})
        p = jobstore.get_job(jid)["progress"]
        assert p == {"stage": "summarizing", "step": "section", "page": 2, "pages": 5, "title": "시스템 구성"}
        cb({"step": "final", "page": 0, "pages": 0})                       # 시도 시작
        cb({"step": "final", "page": 0, "pages": 0, "delta": '{"overview": "가'})
        cb({"step": "final", "page": 0, "pages": 0, "delta": '나"'})
        assert jobstore.get_job(jid)["progress"]["draft"] == '{"overview": "가나"'
        cb({"step": "final", "page": 0, "pages": 0})                       # JSON 이 깨져 다시 시도 → 비움
        assert jobstore.get_job(jid)["progress"]["draft"] == ""
    finally:
        jobstore.reset()


def test_job_records_main_style_progress(client, digital_pdf, monkeypatch):
    """작업 워커가 summarize() 진행(note·section·final + delta)을 받아 끝까지 돌고, 마지막 draft 에 요약 글이 쌓인다."""
    from app.services import jobs as jobstore
    seen = []
    orig = jobstore._progress_cb

    def spy(job_id):
        cb = orig(job_id)

        def wrapped(p):
            cb(p)
            seen.append(dict(jobstore.get_job(job_id)["progress"]))
        return wrapped
    monkeypatch.setattr(jobstore, "_progress_cb", spy)
    doc = upload(client, digital_pdf, "r.pdf").json()["document_id"]
    j = _wait_done(client, client.post("/api/jobs", json={"document_id": doc}).json()["job_id"])
    assert j["status"] == "done", j
    finals = [p for p in seen if p.get("step") == "final"]
    assert finals and finals[-1]["draft"].lstrip().startswith("{") and "overview" in finals[-1]["draft"]


def test_create_or_reuse_returns_existing_without_new_registration():
    """같은 문서·방식 진행중이 있으면 새로 만들지 않고 그걸 돌려준다."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기
        first, fresh = jobstore.create_or_reuse(7, "a.pdf", "sections", "local", None)
        assert fresh is False
        second, reused = jobstore.create_or_reuse(7, "a.pdf", "sections", "local", None)
        assert reused is True
        assert second["job_id"] == first["job_id"]
        assert sum(1 for j in jobstore._jobs.values() if j["document_id"] == 7) == 1
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_create_or_reuse_is_atomic_under_concurrency():
    """동시 등록이 몰려도 같은 문서·방식은 1건만 생긴다 (대량 중복 등록 회귀 방지)."""
    import threading
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기
        barrier = threading.Barrier(8)
        out: list = []

        def run():
            barrier.wait(timeout=10)
            out.append(jobstore.create_or_reuse(9, "a.pdf", "sections", "local", None))

        threads = [threading.Thread(target=run) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert len(out) == 8
        assert {job["job_id"] for job, _ in out} == {out[0][0]["job_id"]}
        assert sum(1 for j in jobstore._jobs.values() if j["document_id"] == 9) == 1
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_reap_stale_holder_unblocks_queue():
    """기한 넘긴 holder 는 실패로 닫고 대기열을 풀어준다 (전부 대기 stall 회귀 방지)."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("stuck", "uploading", time.time() - 100000, document_id=None)
        _put_record("next", "waiting", time.time() - 100)
        got = jobstore._take_next()
        assert got == "next", got
        stuck = jobstore.get_job("stuck")
        assert stuck["status"] == "failed" and stuck["error"]["code"] == "TIMEOUT", stuck
        assert jobstore.get_job("next")["status"] == "uploading"
    finally:
        jobstore.reset()


def test_take_next_does_not_reap_healthy_holder():
    """기한 내 holder 는 건드리지 않는다 (오탐 회수 금지)."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("busy", "uploading", time.time() - 10, document_id=None)
        _put_record("later", "waiting", time.time())
        assert jobstore._take_next() == "busy"
        assert jobstore.get_job("busy")["status"] == "uploading"
        assert jobstore.get_job("later")["status"] == "waiting"
    finally:
        jobstore.reset()


def test_supervise_once_restarts_dead_worker(monkeypatch):
    """죽은 워커를 살리고, 살아 있으면 깨우기만 한다."""
    import threading
    from app.services import jobs as jobstore
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    assert not dead.is_alive()
    monkeypatch.setattr(jobstore, "_worker_thread", dead)
    monkeypatch.setattr(jobstore, "_worker_started", True)
    assert jobstore._supervise_once() == "restarted"
    assert jobstore._worker_thread is not None and jobstore._worker_thread.is_alive()


def test_order_key_tolerates_none_queued_at():
    """queued_at 이 비어도 차례잡기가 터지지 않는다 (등록 시각으로 폴백)."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("linked", "queued", time.time() - 50)
        jobstore._jobs["linked"]["queued_at"] = None
        _put_record("fresh", "queued", time.time() - 10, queued_at=time.time() - 10)
        assert jobstore._take_next() == "linked"   # 누른 시각(created_at) 순
    finally:
        jobstore.reset()


def test_reap_stuck_holder_without_progress():
    """진행 알림이 끊긴 holder 는 전체 기한 전이라도 회수된다."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("stuck", "uploading", time.time() - 100, document_id=None)
        jobstore._jobs["stuck"]["progress_at"] = time.time() - 2000
        _put_record("next", "waiting", time.time() - 10, document_id=None)
        assert jobstore._take_next() == "next"
        got = jobstore.get_job("stuck")
        assert got["status"] == "failed" and got["error"]["code"] == "TIMEOUT", got
    finally:
        jobstore.reset()


def test_reap_keeps_holder_with_recent_progress():
    """최근에 진행한 holder 는 건드리지 않는다."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("busy", "uploading", time.time() - 100, document_id=None)
        jobstore._jobs["busy"]["progress_at"] = time.time()
        _put_record("later", "waiting", time.time(), document_id=None)
        assert jobstore._take_next() == "busy"
        assert jobstore.get_job("busy")["status"] == "uploading"
        assert jobstore.get_job("later")["status"] == "waiting"
    finally:
        jobstore.reset()


def test_awaiting_upload_queues_on_link_and_takes_turn():
    """문서 나오기 전 예약: waiting 으로 대기열에 보이다가 link 때 queued 로 풀려 차례를 받는다.
    실행 전엔 started_at 이 찍히지 않는다 (대기 시간은 기한에 안 들어감)."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기 (단독 실행해도 가로채지 않게)
        up = jobstore.create_upload_job("r.pdf", ai=None)
        pre = jobstore.create_awaiting_upload(up["job_id"], "sections", "local")
        assert pre is not None
        assert pre["status"] == "waiting" and pre["document_id"] is None
        assert pre["started_at"] is None
        jobstore.release_pipeline()                  # 풀자마자 바로 차례를 잡는다 (워커보다 먼저)
        assert jobstore._take_next() == up["job_id"]   # 업로드 본편이 먼저 (pre-link 예약은 건너뜀)
        jobstore.link_document(up["job_id"], 9, "r.pdf")
        got = jobstore.get_job(pre["job_id"])
        assert got["document_id"] == 9 and got["status"] == "queued"
        assert got["queued_at"] is None                # FIFO는 누른 시각(created_at) 기준 유지
        jobstore._set(up["job_id"], status="done", finished_at=time.time())
        assert jobstore._take_next() == pre["job_id"]
    finally:
        jobstore.release_pipeline()
        jobstore.reset()


def test_awaiting_upload_reuses_same_reservation():
    """같은 업로드·방식으로 pre-link 를 연타해도 예약은 1건 (두 번째 호출은 기존 것을 재사용)."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기 (단독 실행해도 가로채지 않게)
        up = jobstore.create_upload_job("r.pdf", ai=None)
        first = jobstore.create_awaiting_upload(up["job_id"], "sections", "local")
        second = jobstore.create_awaiting_upload(up["job_id"], "sections", "local")
        assert first is not None and second is not None
        assert second["job_id"] == first["job_id"]
        other = jobstore.create_awaiting_upload(up["job_id"], "default", "local")
        assert other is not None and other["job_id"] != first["job_id"]
    finally:
        jobstore.release_pipeline()
        jobstore.reset()


def test_cancel_and_fail_cascade_to_awaiting():
    """업로드가 끝나기 전에 죽으면 딸린 사전 등록도 함께 실패로 닫힌다 (고아 방지)."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기 (단독 실행해도 가로채지 않게)
        up = jobstore.create_upload_job("r.pdf", ai=None)
        pre = jobstore.create_awaiting_upload(up["job_id"], "sections", "local")
        assert pre is not None
        assert jobstore.cancel_job(up["job_id"]) is True
        got = jobstore.get_job(pre["job_id"])
        assert got["status"] == "failed" and got["error"]["code"] == "CANCELLED"
        assert jobstore.fail_dependents(up["job_id"], jobstore.TIMEOUT_ERROR) == 0  # 이미 끝난 건 제외
    finally:
        jobstore.release_pipeline()
        jobstore.reset()


def test_prelink_queue_flips_on_link_and_skips_worker():
    """문서 나오기 전 예약: waiting 으로 대기열에 보이다 link 때 queued 로 풀린다.
    워커는 link 전엔 집지 않는다 (upload_job_id 가 붙은 waiting 제외)."""
    import time
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        _put_record("up1", "uploading", time.time(), document_id=None)
        pre = jobstore.create_awaiting_upload("up1", "sections", "local")
        assert pre is not None
        assert pre["status"] == "waiting" and pre["document_id"] is None
        assert pre["content_hash"] is None   # _put_record 에는 해시가 없음
        assert jobstore._take_next() == "up1"          # 본편 먼저, 예약은 건너뜀
        jobstore.link_document("up1", 9, "r.pdf")
        got = jobstore.get_job(pre["job_id"])
        assert got["document_id"] == 9 and got["status"] == "queued"
        assert jobstore.create_awaiting_upload("nope", "sections", "local") is None
        _put_record("up2", "extracting", time.time(), document_id=None)
        assert jobstore.create_awaiting_upload("up2", "sections", "local") is not None
    finally:
        jobstore.reset()


def test_same_mode_prelink_registers_and_defers_auto():
    """같은 방식도 사전 예약은 별도 레코드로 미리 걸린다. 연결되면 그쪽이 요약까지 가고
    업로드 본편의 자동 실행은 꺼진다 (같은 문서·방식 2건 방지)."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기
        up = jobstore.create_upload_job("r.pdf", ai=None, mode="sections")
        got = jobstore.create_awaiting_upload(up["job_id"], "sections", "local")
        assert got is not None and got["job_id"] != up["job_id"]
        assert got["status"] == "waiting"
        jobstore.link_document(up["job_id"], 42, "r.pdf")
        assert jobstore.get_job(got["job_id"])["status"] == "queued"
        assert jobstore.get_job(got["job_id"])["document_id"] == 42
        assert jobstore._jobs[up["job_id"]].get("auto") is False   # 본편 자동 실행은 양보
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_diff_mode_prelink_keeps_auto_upload():
    """다른 방식 사전 예약은 업로드 본편의 자동 실행을 건드리지 않는다."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기
        up = jobstore.create_upload_job("r.pdf", ai=None, mode="default")
        got = jobstore.create_awaiting_upload(up["job_id"], "sections", "local")
        assert got is not None and got["job_id"] != up["job_id"]
        jobstore.link_document(up["job_id"], 43, "r.pdf")
        assert jobstore._jobs[up["job_id"]].get("auto") is True
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_same_mode_prelink_creates_reservation_when_auto_queue_off(monkeypatch):
    """자동 요약이 꺼져 있으면 같은 방식도 예약이 필요하다 (업로드 레코드가 요약까지 안 가므로)."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        assert jobstore.acquire_pipeline() is True
        monkeypatch.setattr(jobstore, "auto_queue_enabled", lambda cfg=None: False)
        up = jobstore.create_upload_job("r.pdf", ai=None, mode="sections")
        got = jobstore.create_awaiting_upload(up["job_id"], "sections", "local")
        assert got is not None and got["job_id"] != up["job_id"]
        assert got["status"] == "waiting"
        assert jobstore._jobs[got["job_id"]].get("upload_job_id") == up["job_id"]
    finally:
        jobstore.reset()
        jobstore.release_pipeline()


def test_prelink_visible_in_queue_then_starts_on_link(make_client):
    """POST /api/jobs {upload_job_id} → 추출 중에도 대기열에 waiting 으로 바로 보인다.
    연결되면 queued 로 풀린다 (추가 POST 없이)."""
    import pymupdf
    from app.services import jobs as jobstore
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "사전 예약 재현용 한 줄.")
    tiny = doc.tobytes()
    with make_client(patch={"jobs": {"auto_queue": True}}) as client:
        jobstore.reset()
        assert jobstore.acquire_pipeline() is True   # 워커 발 묶기 (등록 직후 상태 결정적 확인)
        try:
            up = client.post("/api/documents", files={"file": ("r.pdf", tiny, "application/pdf")})
            assert up.status_code == 202, up.text
            up_id = up.json()["job_id"]
            pre = client.post("/api/jobs", json={"upload_job_id": up_id, "mode": "sections"})
            assert pre.status_code == 200, pre.text
            body = pre.json()
            assert body["document_id"] is None and body["status"] == "waiting", body
            assert body["mode"] == "sections"
            items = client.get("/api/jobs").json()["items"]
            assert any(j["job_id"] == body["job_id"] and j["status"] == "waiting" for j in items)
        finally:
            jobstore.release_pipeline()              # 풀면 워커가 추출→연결까지 간다
        linked = None
        t0 = time.time()
        while time.time() - t0 < 120:
            j = client.get(f"/api/jobs/{body['job_id']}").json()
            if j["document_id"] is not None:
                linked = j
                break
            assert j["status"] != "failed", j.get("error")
            time.sleep(0.5)
        assert linked and linked["status"] in ("queued", "running", "done"), linked
