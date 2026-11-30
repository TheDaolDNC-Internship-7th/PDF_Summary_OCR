"""테스트는 가짜 AI 로만 돈다 (실제 모델 실행 없음).

DB: 운영 DB 와 분리된 테스트 전용 PostgreSQL (MIG-09). 테스트마다 모든 테이블을 비운다.
  PDFBRIEF_TEST_DATABASE_URL=postgresql://pdfbrief:<비밀번호>@127.0.0.1:5432/pdfbrief_test uv run pytest
환경변수가 없거나 접속이 안 되면 DB 가 필요한 테스트는 이유를 표시하고 건너뛴다.
"""
from __future__ import annotations

import io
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
        cfg = config.with_patch({"storage": {"data_dir": str(tmp_path / "data"), "log_dir": str(tmp_path / "logs")},
                                 "database": {"url": TEST_DB}, "ai": {"mode": "fake"}, **(patch or {})})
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


def upload(client, data: bytes, name: str):
    return client.post("/api/documents", files={"file": (name, data, "application/octet-stream")})
