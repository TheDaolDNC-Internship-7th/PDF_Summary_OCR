"""HWP/HWPX 업로드 연결 테스트 (검증·변환 배관).

- validate/to_pdf/extract 테스트는 DB 없이 돈다.
- API 업로드 테스트는 make_client 를 쓰므로 DB 없으면 자동 스킵 (conftest).
- 실제 rhwp 바이너리가 없어도 스텁으로 돈다. 실바이너리 검증은 tools/hwp_cli.py 로 수동.
"""
from __future__ import annotations

import io
import zipfile

import pymupdf
import pytest

from app import config
from app.errors import ExtractFailed, InvalidFileType
from app.services import extract
from app.services.ai import FakeAI
from app.services.hwp import to_pdf
from conftest import upload

OLE = bytes.fromhex("D0CF11E0A1B11AE1")      # HWP 5.0 = OLE 복합 문서 (실샘플 확인)
# 영문으로 둔다: pymupdf 기본 폰트(helvetica)는 한글을 넣지 못한다
STUB_TEXT = "stub converted text layer passes the twenty chars rule easily"


def _hwpx_bytes(with_marker=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/content.hpf" if with_marker else "doc.txt", "<root/>")
    return buf.getvalue()


def _cfg(**kw):
    base = {"upload": {"allowed_exts": [".pdf", ".png", ".hwp", ".hwpx"], "max_mb": 20}}
    base.update(kw)
    return base


def _stub_pdf_bytes():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), STUB_TEXT)
    return doc.tobytes()


def _stub_bin(tmp_path, monkeypatch, fail=False):
    """가짜 rhwp: -o 경로에 미리 만든 PDF 복사 + 매니페스트 출력 (FAIL=1 이면 exit 1)."""
    pdf = tmp_path / "stub.pdf"
    pdf.write_bytes(_stub_pdf_bytes())
    sh = tmp_path / "rhwp"
    sh.write_text('#!/bin/sh\nif [ "$STUB_FAIL" = "1" ]; then echo "stub boom" >&2; exit 1; fi\n'
                  'out=""; prev=""; for a in "$@"; do if [ "$prev" = "-o" ]; then out="$a"; fi; prev="$a"; done\n'
                  'cp "$STUB_PDF" "$out"\n'
                  'echo \'{"schemaVersion":"1.0","pageCount":1,"renderedCount":1}\'\n')
    sh.chmod(0o755)
    monkeypatch.setenv("STUB_PDF", str(pdf))
    monkeypatch.setenv("STUB_FAIL", "1" if fail else "0")
    return str(sh)


# ---------------------------------------------------------------- 검증
def test_validate_hwp_kind():
    assert extract.validate(OLE + bytes(100), "보고서.hwp", _cfg()) == "hwp"


def test_validate_hwpx_kind():
    assert extract.validate(_hwpx_bytes(), "보고서.hwpx", _cfg()) == "hwp"


def test_validate_hwp_bad_signature():
    with pytest.raises(InvalidFileType):
        extract.validate(b"\x89PNG\r\n\x1a\n" + bytes(100), "가짜.hwp", _cfg())


def test_validate_hwpx_without_marker():
    with pytest.raises(InvalidFileType):
        extract.validate(_hwpx_bytes(with_marker=False), "가짜.hwpx", _cfg())


def test_validate_still_rejects_other_exts():
    with pytest.raises(InvalidFileType):
        extract.validate(b"xxx", "문서.doc", _cfg())


# ---------------------------------------------------------------- 변환 배관
def test_to_pdf_stub_success(tmp_path, monkeypatch):
    pdf, manifest = to_pdf(b"fake-hwp-bytes", ".hwp", {"hwp": {"bin": _stub_bin(tmp_path, monkeypatch)}})
    assert pdf.startswith(b"%PDF-") and manifest["renderedCount"] == 1


def test_to_pdf_stub_failure(tmp_path, monkeypatch):
    with pytest.raises(ExtractFailed):
        to_pdf(b"fake-hwp-bytes", ".hwp", {"hwp": {"bin": _stub_bin(tmp_path, monkeypatch, fail=True)}})


def test_to_pdf_no_binary(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKEND_DIR", tmp_path)
    monkeypatch.delenv("RHWP_BIN", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ExtractFailed):
        to_pdf(b"fake-hwp-bytes", ".hwp", {"hwp": {"bin": str(tmp_path / "없음")}})


def test_extract_hwpx_uses_converted_text_layer(tmp_path, monkeypatch):
    pages, ocr_model, _ = extract.extract(_hwpx_bytes(), "hwp", FakeAI(),
                                          {"hwp": {"bin": _stub_bin(tmp_path, monkeypatch)}})
    assert STUB_TEXT in pages[0]["text"] and pages[0]["source"] == "text_layer" and ocr_model is None


# ---------------------------------------------------------------- API (DB 필요)
@pytest.mark.xfail(strict=True, reason="## HWP-SAVE: schema.sql file_type CHECK 에 'hwp' 추가 전 (다음 에이전트 작업)")
def test_upload_hwpx_saves_hwp_kind(make_client, tmp_path, monkeypatch):
    stub = _stub_bin(tmp_path, monkeypatch)
    with make_client(patch={"hwp": {"bin": stub}}) as c:
        r = upload(c, _hwpx_bytes(), "보고서.hwpx")
        assert r.status_code == 200, r.text
        detail = c.get(f"/api/documents/{r.json()['document_id']}").json()
        assert detail["file_type"] == "hwp" and STUB_TEXT in detail["text"]
