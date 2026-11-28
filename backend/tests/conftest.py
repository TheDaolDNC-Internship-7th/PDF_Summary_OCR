"""테스트는 가짜 AI 로만 돈다 (실제 모델 실행 없음). 데이터는 임시 폴더."""
from __future__ import annotations

import io
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import config
from app.main import create_app
from app.services.ai import FakeAI

SAMPLES = Path(__file__).resolve().parents[2] / "bench" / "samples"


@pytest.fixture
def make_client(tmp_path):
    def _make(ai=None, patch: dict | None = None):
        cfg = config.with_patch({"storage": {"data_dir": str(tmp_path / "data"), "log_dir": str(tmp_path / "logs")},
                                 "ai": {"mode": "fake"}, **(patch or {})})
        return TestClient(create_app(cfg, ai=ai or FakeAI()))
    return _make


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
