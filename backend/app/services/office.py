"""DOCX·XLSX·PPTX (및 구형 DOC·XLS·PPT) → PDF 변환 (LibreOffice headless 호출).

- 변환 결과가 PDF 바이트이므로 이후 처리는 기존 PDF 추출 경로를 그대로 쓴다 (HWP 와 동일).
- 바이너리 탐색 순서: 설정 office.bin → 환경변수 OFFICE_BIN → 자동 설치 모듈 탐색 → PATH 의 soffice.
- 동시 변환이 LibreOffice 사용자 프로필을 공유해 충돌하지 않도록 변환마다
  임시 프로필(-env:UserInstallation)을 쓴다.
- 글꼴: 변환 전에 문서의 모든 글꼴을 이 PC 의 보편 한글 글꼴 하나로 바꾸고, 그 글꼴 파일을 임시 프로필에 넣는다
  (office_fonts, 한글 깨짐 방지).
  구형 doc/xls/ppt 는 먼저 docx/xlsx/pptx 로 바꾼 뒤 글꼴을 바꾸고 PDF 로 (LibreOffice 2회).
"""
from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .. import config
from ..errors import ExtractFailed
from ..libre_office_install import find_soffice
from . import office_fonts

log = logging.getLogger("pdfbrief.office")

OFFICE_EXTS = (".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt")
_LEGACY_TO_OOXML = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
_OOXML_MARKERS = {"word/document.xml": ".docx", "xl/workbook.xml": ".xlsx", "ppt/presentation.xml": ".pptx"}
# 구형 OLE 문서의 대표 스트림 이름 (디렉터리 항목은 UTF-16LE)
_OLE_STREAMS = {".doc": "WordDocument", ".xls": "Workbook", ".ppt": "PowerPoint Document"}


def sniff_suffix(data: bytes, fallback: str = ".docx") -> str:
    """내용으로 실제 종류(.docx/.xlsx/.pptx/.doc/.xls/.ppt)를 판별. 모르면 fallback."""
    if data[:2] == b"PK":
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except zipfile.BadZipFile:
            return fallback
        return next((ext for part, ext in _OOXML_MARKERS.items() if part in names), fallback)
    for ext, stream in _OLE_STREAMS.items():
        if stream.encode("utf-16-le") in data:
            return ext
    if "Book".encode("utf-16-le") in data:                     # Excel 5/95 는 'Book'
        return ".xls"
    return fallback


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
    raise ExtractFailed(f"Office 변환기(LibreOffice)를 찾을 수 없음 (확인: {', '.join(cands) or '(설정 없음)'}, PATH, 기본 설치 위치). "
                        "서버 시작 시 자동 설치되거나 수동 설치 필요")


def available(cfg: dict) -> tuple[bool, str]:
    """(사용 가능 여부, 바이너리 경로 또는 사유)."""
    try:
        return True, find_bin(cfg)
    except ExtractFailed as e:
        return False, str(e)


def to_pdf(data: bytes, suffix: str, cfg: dict) -> tuple[bytes, dict]:
    """Office 바이트 → (PDF 바이트, {"font": 바꾼 글꼴 또는 None}). 실패하면 ExtractFailed."""
    office = cfg.get("office", {}) or {}
    timeout = float(office.get("timeout_s", 180))
    exe = find_bin(cfg)
    suffix = sniff_suffix(data, suffix.lower() if suffix.lower() in OFFICE_EXTS else ".docx")
    picked = office_fonts.pick_font(cfg)
    font = picked[0] if picked else None
    with tempfile.TemporaryDirectory(prefix="office2pdf_") as td:
        src = Path(td) / f"input{suffix}"
        src.write_bytes(data)
        log.info("office convert suffix=%s bytes=%d font=%s timeout=%.0fs", suffix, len(data), font, timeout)
        if picked:
            office_fonts.install_into_profile(Path(td) / "profile", picked[1])   # headless 가 시스템 글꼴을 못 볼 때 대비
            if suffix in _LEGACY_TO_OOXML:                     # 구형은 글꼴을 바꿀 수 있게 먼저 OOXML 로
                src = _soffice(exe, td, src, _LEGACY_TO_OOXML[suffix].lstrip("."), timeout, "ooxml")
            try:
                src.write_bytes(office_fonts.rewrite_ooxml(src.read_bytes(), font))
            except (zipfile.BadZipFile, KeyError, OSError) as e:   # 바꾸지 못하면 원래 글꼴로 변환은 계속
                log.warning("office font rewrite skipped: %s", e)
        pdf = _soffice(exe, td, src, "pdf", timeout, "pdf").read_bytes()
        if not pdf.startswith(b"%PDF-"):
            raise ExtractFailed("Office 변환 결과가 PDF 가 아님")
        log.info("office convert ok pdf_bytes=%d", len(pdf))
        return pdf, {"font": font}


def _soffice(exe: str, td: str, src: Path, target: str, timeout: float, step: str) -> Path:
    """soffice --convert-to target → 결과 파일 경로 (같은 폴더 다른 이름). 실패하면 ExtractFailed."""
    outdir = Path(td) / f"out_{step}"
    outdir.mkdir(exist_ok=True)
    # 프로필 경로는 올바른 file URI 로 (Windows 의 역슬래시·한글 사용자 폴더를 그대로 넣으면 soffice 가 rc=1 로 바로 끝남 — DF-27)
    profile_uri = (Path(td) / "profile").resolve().as_uri()
    cmd = [exe, "--headless", f"-env:UserInstallation={profile_uri}",
           "--convert-to", target, "--outdir", str(outdir), str(src)]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=dict(os.environ))
    except subprocess.TimeoutExpired as e:
        raise ExtractFailed(f"Office 변환 제한 시간({timeout:.0f}s) 초과") from e
    out = outdir / f"{src.stem}.{target}"
    err = (p.stderr or b"").decode("utf-8", "replace")
    if p.returncode != 0 or not out.exists():
        log.warning("office convert(%s) failed rc=%s stderr=%s", step, p.returncode, err[-2000:])
        raise ExtractFailed(f"Office 변환 실패: {err.strip()[-500:] or '원인 불명'}")
    final = Path(td) / f"{step}_{src.stem}.{target}"
    out.replace(final)
    return final
