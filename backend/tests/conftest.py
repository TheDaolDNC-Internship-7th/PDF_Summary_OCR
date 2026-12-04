"""테스트는 가짜 AI 로만 돈다 (실제 모델 실행 없음).

DB: 운영 DB 와 분리된 테스트 전용 PostgreSQL (MIG-09). 테스트마다 모든 테이블을 비운다.
  PDFBRIEF_TEST_DATABASE_URL=postgresql://pdfbrief:<비밀번호>@127.0.0.1:5432/pdfbrief_test uv run pytest
환경변수가 없거나 접속이 안 되면 DB 가 필요한 테스트는 이유를 표시하고 건너뛴다.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path

import psycopg
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import config, db
from app.main import create_app
from app.services.ai import FakeAI

SAMPLES = Path(__file__).resolve().parents[2] / "bench" / "samples"
TEST_DB = os.environ.get("PDFBRIEF_TEST_DATABASE_URL")


def _db_problem() -> str | None:
    if not TEST_DB:
        return "PDFBRIEF_TEST_DATABASE_URL 미설정 (README '테스트' 참고)"
    if not TEST_DB.rstrip("/").rsplit("/", 1)[-1].endswith("_test"):
        return "테스트 DB 이름은 _test 로 끝나야 함 (운영 DB 보호 — 테스트가 모든 데이터를 지움)"
    try:
        with psycopg.connect(TEST_DB, connect_timeout=3):
            return None
    except psycopg.OperationalError as e:
        return f"테스트 DB 접속 실패: {str(e).strip().splitlines()[0]}"


DB_PROBLEM = _db_problem()
needs_db = pytest.mark.skipif(DB_PROBLEM is not None, reason=DB_PROBLEM or "")


@pytest.fixture
def make_client(tmp_path):
    if DB_PROBLEM:
        pytest.skip(DB_PROBLEM)

    def _make(ai=None, patch: dict | None = None):
        # 테스트는 기본적으로 자동 등록(auto_queue)을 끈다 — 업로드가 조용히 끝나야
        # 각 테스트가 요약·색인을 명시적으로 몰아 결정적으로 검증할 수 있다.
        # 자동 등록 자체는 test_upload_registers_job_and_auto_queues_summary 가 켜고 검증한다.
        merged: dict = {"storage": {"data_dir": str(tmp_path / "data"), "log_dir": str(tmp_path / "logs")},
                        "database": {"url": TEST_DB}, "ai": {"mode": "fake"},
                        "jobs": {"auto_queue": False}}
        for k, v in (patch or {}).items():
            if isinstance(v, dict) and isinstance(merged.get(k), dict):
                merged[k] = {**merged[k], **v}
            else:
                merged[k] = v
        cfg = config.with_patch(merged)
        return TestClient(create_app(cfg, ai=ai or FakeAI()))
    yield _make


@pytest.fixture(autouse=True)
def _clean_db(request):
    """DB 를 쓰는 테스트 전후로 데이터를 비운다."""
    yield
    if "make_client" in request.fixturenames and not DB_PROBLEM:
        db.init(TEST_DB)
        db.truncate_all()
        db.close()


@pytest.fixture
def client(make_client):
    with make_client() as c:
        yield c


@pytest.fixture
def digital_pdf() -> bytes:
    return (SAMPLES / "ko_report.pdf").read_bytes()


@pytest.fixture
def scan_png() -> bytes:
    return (SAMPLES / "ko_report_p1_scan.jpg").read_bytes()


@pytest.fixture
def scanned_pdf() -> bytes:
    """텍스트 레이어 없는(이미지만 있는) 2페이지 PDF."""
    img = Image.open(SAMPLES / "ko_report_p1.png")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = pymupdf.open()
    for _ in range(2):
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buf.getvalue())
    return doc.tobytes()


class _UploadResult:
    """업로드 동기 응답 흉내. 202 접수 뒤 추출 완료까지 기다렸다가 예전 형식으로 돌려준다.
    (B안: 업로드 즉시 202 반환, 추출·요약은 워커가 순차 처리)"""

    def __init__(self, status_code: int, payload: dict, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self._payload


def _linked_doc(client, job_id: str, timeout: float = 180.0) -> int:
    """추출 완료(문서 연결)까지 기다렸다가 문서 ID 를 돌려준다. 실패하면 그대로 터뜨린다."""
    import time as _time
    t0 = _time.time()
    while True:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["document_id"] is not None:
            return j["document_id"]
        if j["status"] == "failed":
            raise AssertionError(f"upload job failed: {job_id} {j.get('error')}")
        assert _time.time() - t0 < timeout, f"upload job {job_id} not linked in {timeout}s"
        _time.sleep(0.5)


def upload(client, data: bytes, name: str, **form_fields):
    """업로드 후 추출 완료까지 기다렸다가 예전 동기 응답 모양으로 돌려준다.
    검증 실패(415/413 등)는 그대로 일반 오류 응답이 온다."""
    r = client.post("/api/documents", files={"file": (name, data, "application/octet-stream")},
                    data=form_fields or None)
    if r.status_code != 202:
        return r
    job = r.json()
    doc = client.get(f"/api/documents/{_linked_doc(client, job['job_id'])}").json()
    return _UploadResult(200, {
        "document_id": doc["document_id"],
        "file_name": doc["file_name"],
        "page_count": doc["page_count"],
        "ocr_used": doc["ocr_used"],
        # 예전 응답의 ocr_pages(OCR 쪽 + 그림 속 글자 영역)와 같은 의미. 영역 정보는
        # 상세에 없으므로 그림 판독(rescued) 블록이 있는 쪽으로 근사한다.
        "ocr_pages": sorted({p["page_no"] for p in doc["pages"]
                             if p["source"] == "ocr" or
                             any(b.get("rescued") for b in (p.get("blocks") or []))}),
    })
