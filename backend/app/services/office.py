"""DOCX·XLSX·PPTX (및 구형 DOC·XLS·PPT) → PDF 변환 (LibreOffice headless 호출).

- 변환 결과가 PDF 바이트이므로 이후 처리는 기존 PDF 추출 경로를 그대로 쓴다 (HWP 와 동일).
- 바이너리 탐색 순서: 설정 office.bin → 환경변수 OFFICE_BIN → 자동 설치 모듈 탐색 → PATH 의 soffice.
- 동시 변환이 LibreOffice 사용자 프로필을 공유해 충돌하지 않도록 변환마다
  임시 프로필(-env:UserInstallation)을 쓴다.
- 폰트는 시스템 폰트를 쓴다 (한글 문서면 OS 에 한글 폰트 필요).
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .. import config
from ..errors import ExtractFailed
from ..libre_office_install import find_soffice

log = logging.getLogger("pdfbrief.office")

OFFICE_EXTS = (".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt")


def find_bin(cfg: dict) -> str:
    """쓸 수 있는 soffice 실행 파일 경로. 없으면 ExtractFailed."""
    office = cfg.get("office", {}) or {}
    cands = []
    if office.get("bin"):
        cands.append(str(config.resolve(office["bin"])))
    if os.environ.get("OFFICE_BIN"):
        cands.append(os.environ["OFFICE_BIN"])
    for c in cands:
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return c
    found = find_soffice() or shutil.which("soffice") or shutil.which("soffice.bin")
    if found:
        return found
    raise ExtractFailed(f"Office 변환기(LibreOffice)를 찾을 수 없음 (확인: {', '.join(cands) or '(없음)'}, PATH). "
                        "서버 시작 시 자동 설치되거나 수동 설치 필요")


def available(cfg: dict) -> tuple[bool, str]:
    """(사용 가능 여부, 바이너리 경로 또는 사유)."""
    try:
        return True, find_bin(cfg)
    except ExtractFailed as e:
        return False, str(e)


def to_pdf(data: bytes, suffix: str, cfg: dict) -> tuple[bytes, dict]:
    """Office 바이트 → (PDF 바이트, {}). 실패하면 ExtractFailed."""
    office = cfg.get("office", {}) or {}
    timeout = float(office.get("timeout_s", 180))
    exe = find_bin(cfg)
    suffix = suffix.lower() if suffix.lower() in OFFICE_EXTS else ".docx"
    with tempfile.TemporaryDirectory(prefix="office2pdf_") as td:
        src = Path(td) / f"input{suffix}"
        src.write_bytes(data)
        cmd = [exe, "--headless", f"-env:UserInstallation=file:///{td}/profile",
               "--convert-to", "pdf", "--outdir", td, str(src)]
        log.info("office convert suffix=%s bytes=%d timeout=%.0fs", suffix, len(data), timeout)
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=dict(os.environ))
        except subprocess.TimeoutExpired as e:
            raise ExtractFailed(f"Office 변환 제한 시간({timeout:.0f}s) 초과") from e
        out = Path(td) / "input.pdf"
        err = (p.stderr or b"").decode("utf-8", "replace")
        if p.returncode != 0 or not out.exists():
            log.warning("office convert failed rc=%s stderr=%s", p.returncode, err[-2000:])
            raise ExtractFailed(f"Office 변환 실패: {err.strip()[-500:] or '원인 불명'}")
        pdf = out.read_bytes()
        if not pdf.startswith(b"%PDF-"):
            raise ExtractFailed("Office 변환 결과가 PDF 가 아님")
        log.info("office convert ok pdf_bytes=%d", len(pdf))
        return pdf, {}
