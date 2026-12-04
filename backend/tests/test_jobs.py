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


def test_prelink_queue_visible_then_starts_on_link(make_client, digital_pdf):
    """문서 나오기 전 예약: 업로드 중 누른 구간별이 waiting 으로 대기열에 바로 보인다.
    연결되면 자동으로 요약까지 간다 (중간에 POST /api/jobs 불필요).
    워커를 잠깐 묶어 둬서 등록 직후 상태를 결정적으로 확인한다."""
    import time as _time
    from app.services import jobs as jobstore
    with make_client(patch={"jobs": {"auto_queue": True}}) as client:
        jobstore.reset()                              # 이전 테스트 잔재 제거
        assert jobstore.acquire_pipeline() is True    # 워커 발 묶기
        try:
            up = client.post("/api/documents", files={"file": ("r.pdf", digital_pdf, "application/octet-stream")})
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
            jobstore.release_pipeline()               # 풀면 워커가 추출→연결→요약까지 간다
        t0 = _time.time()
        linked = None
        while _time.time() - t0 < 180:
            j = client.get(f"/api/jobs/{body['job_id']}").json()
            if j["document_id"] is not None:
                linked = j
                break
            assert j["status"] != "failed", j.get("error")
            _time.sleep(0.5)
        assert linked and linked["status"] in ("queued", "running", "done"), linked
        j = _wait_done(client, body["job_id"])
        assert j["status"] == "done" and j["result"]["summary"]["overview"], j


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
    """접수 때 내용 해시를 기록하고 API 로 노출한다 (프론트의 동일 내용 판정용 ID)."""
    from app.services import jobs as jobstore
    jobstore.reset()
    try:
        a = jobstore.create_upload_job("다른이름.pdf", ai=None, content_hash="h1")
        assert a["content_hash"] == "h1"
        assert jobstore.get_job(a["job_id"])["content_hash"] == "h1"
    finally:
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
