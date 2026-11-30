"""업로드 검증 + 텍스트 추출 (FR-01, FR-03, FR-04, NFR-06).

PDF: 쪽마다 구조를 분석해(pdf_layout) 텍스트 레이어를 먼저 쓰고(FR-03), OCR(FR-04)은 필요한 곳에만 —
     글자 없는 스캔·인포그래픽 쪽은 쪽 전체, 글자가 있는 쪽은 큰 그림 영역만, 빈 쪽은 건너뜀.
이미지(PNG/JPEG/TIFF): 전부 OCR. 여러 장짜리 TIFF 는 장마다 한 페이지.
HWP/HWPX: rhwp 로 PDF 변환 뒤 PDF 경로로 처리 (추출 결과는 변환본 기준).
"""
from __future__ import annotations

import io
import logging
import re
import time
import zipfile
from pathlib import Path
from typing import NamedTuple

import pymupdf
from PIL import Image, ImageOps, UnidentifiedImageError

from ..errors import AppError, ExtractFailed, FileTooLarge, InvalidFileType, TooManyPages
from .ai import AIService
from .hwp import to_pdf
from . import pdf_layout

log = logging.getLogger("pdfbrief.extract")

# 파일 서명(매직 바이트) — 확장자만 바꾼 파일을 막는다 (NFR-06)
SIGNATURES = {
    ".pdf": [b"%PDF-"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".tif": [b"II*\x00", b"MM\x00*"],
    ".tiff": [b"II*\x00", b"MM\x00*"],
    ".hwp": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],   # HWP 5.0 = OLE 복합 문서
    ".hwpx": [b"PK\x03\x04"],                        # HWPX = ZIP (내부는 _is_hwpx 로 2차 확인)
}


def _is_hwpx(data: bytes) -> bool:
    """ZIP 안에 HWPX 표시(mimetype + Contents/content.hpf)가 있는지 (실샘플 확인)."""
    try:
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    except zipfile.BadZipFile:
        return False
    return "mimetype" in names and any("content.hpf" in n for n in names)


def validate(data: bytes, filename: str, cfg: dict) -> str:
    """통과하면 'pdf' | 'image' | 'hwp' 반환."""
    up = cfg.get("upload", {})
    ext = Path(filename).suffix.lower()
    if ext not in up.get("allowed_exts", list(SIGNATURES)):
        raise InvalidFileType(f"허용되지 않은 확장자: {ext or '(없음)'}")
    max_mb = float(up.get("max_mb", 20))
    if len(data) > max_mb * 1024 * 1024:
        raise FileTooLarge(f"{len(data) / 2**20:.1f}MB > {max_mb:g}MB", message=f"파일 크기는 {max_mb:g}MB 이하여야 합니다.")
    if not len(data):
        raise InvalidFileType("빈 파일")
    head = data[:16]
    sig = SIGNATURES.get(ext, [])
    # PDF 는 앞부분에 쓰레기 바이트가 조금 붙는 경우가 있어 첫 1KB 안에서 찾는다
    ok = any(data[:1024].find(s) >= 0 for s in sig) if ext == ".pdf" else any(head.startswith(s) for s in sig)
    if not ok:
        raise InvalidFileType(f"파일 내용이 {ext} 형식이 아님 (서명 불일치)")
    if ext == ".hwpx" and not _is_hwpx(data):
        raise InvalidFileType("HWPX 표시(zip)가 아님 (내부 구조 불일치)")
    return "pdf" if ext == ".pdf" else ("hwp" if ext in (".hwp", ".hwpx") else "image")


# --------------------------------------------------------------- OCR 결과 정리
_REF = re.compile(r"<\|ref\|>.*?<\|/ref\|>", re.S)
_DET = re.compile(r"<\|det\|>.*?<\|/det\|>", re.S)
# <BLOCK>종류[x0, y0, x1, y1]<FORK>내용 — 종류 뒤에 <LEVEL1> 같은 제목 단계가 붙기도 한다 (고해상도 입력에서 확인)
_BLOCK = re.compile(r"<BLOCK>\s*[A-Za-z_]+\s*(?:<LEVEL\d+>)?\s*\[[^\]]*\]\s*(<FORK>)?")
_TAGS = re.compile(r"<\|[^|>]*\|>|</?(PAGE|BLOCK|FORK)>|</?LEVEL\d+>")
_BLOCKS = re.compile(r"<BLOCK>\s*([A-Za-z_]+)\s*(?:<LEVEL\d+>)?\s*\[([^\]]*)\]\s*(?:<FORK>)?(.*?)(?=<BLOCK>|<PAGE>|\Z)", re.S)
_FIG = "\ue000FIG{}\ue000"                       # 그림 읽기 결과가 들어갈 자리 (마지막에 채움)
_FIG_RE = re.compile(r"\ue000FIG(\d+)\ue000")


def clean_ocr_text(raw: str) -> str:
    """OCR 모델의 레이아웃 표시(블록 종류·좌표·특수 토큰)를 지우고 줄바꿈은 유지."""
    t = _REF.sub("", raw or "")
    t = _DET.sub("", t)
    t = _BLOCK.sub("", t)
    t = _TAGS.sub("", t)
    lines = [ln.rstrip() for ln in t.splitlines()]
    t = "\n".join(lines).strip()
    return re.sub(r"\n{3,}", "\n\n", t)


def parse_blocks(raw: str) -> list[tuple[str, tuple[float, float, float, float] | None, str]]:
    """레이아웃 출력 → [(종류, 0~1000 비율 좌표, 내용)]. 레이아웃 표시가 없는 출력이면 []."""
    out = []
    for kind, box, content in _BLOCKS.findall(raw or ""):
        try:
            x0, y0, x1, y1 = (float(v) for v in box.split(","))
            b = (x0, y0, x1, y1)
        except ValueError:
            b = None
        out.append((kind, b, content))
    return out


# 그림 읽기 모델이 '읽을 글자가 없다'고 답한 경우 (프롬프트로 '없음' 을 요청하지만 문장으로 답하기도 함)
_NO_TEXT = re.compile(r"^\s*\(?\s*없음\s*\)?\s*$|보이지 않습니다|포함되어 있지 않|확인할 수 없습니다|읽을 수 있는 (글자|텍스트)가 없")


def clean_figure_text(t: str) -> str:
    """비전 모델이 붙이는 마크다운 강조·글머리표를 걷어낸다. '글자 없음' 답은 빈 문자열."""
    if _NO_TEXT.search((t or "").strip()[:200]):
        return ""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t or "")
    t = re.sub(r"^\s*[*•]\s+", "- ", t, flags=re.M)
    t = re.sub(r"\\([*_#|\[\]()-])", r"\1", t)                     # 마크다운 이스케이프 \* → *
    t = re.sub(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$\n?", "", t, flags=re.M)   # 표 구분줄 |---|---|
    return re.sub(r"\n{3,}", "\n\n", "\n".join(ln.rstrip() for ln in t.splitlines())).strip()


def uncovered_ink(img: Image.Image, boxes: list[tuple[float, float, float, float]]) -> float:
    """쪽 이미지의 '잉크'(배경색과 다른 픽셀) 중 OCR 블록 어디에도 안 들어간 비율.
    OCR 모델이 그래프를 블록으로 표시조차 하지 않고 건너뛴 경우를 잡는다 (빈 여백은 잉크가 아니라 무시)."""
    g = img.convert("L")
    g.thumbnail((200, 200))
    w, h = g.size
    px = g.load()
    covered = [[False] * w for _ in range(h)]
    for x0, y0, x1, y1 in boxes:
        for y in range(max(0, int(y0 * h / 1000)), min(h, int(y1 * h / 1000) + 1)):
            for x in range(max(0, int(x0 * w / 1000)), min(w, int(x1 * w / 1000) + 1)):
                covered[y][x] = True
    hist = g.histogram()
    bg = max(range(256), key=hist.__getitem__)          # 가장 흔한 밝기 = 배경 (흰색이 아닌 배경색도 처리)
    ink = out = 0
    for y in range(h):
        for x in range(w):
            if abs(px[x, y] - bg) > 25:
                ink += 1
                out += not covered[y][x]
    return out / ink if ink else 0.0


def _png(img: Image.Image, max_side: int) -> bytes:
    img = ImageOps.exif_transpose(img).convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class Extracted(NamedTuple):
    pages: list[dict]               # [{page_no, text, source}]
    ocr_model: str | None           # 실제 쓴 OCR 모델 (OCR 쪽이 없으면 None)
    took: float                     # 소요 초 (HWP 는 변환 시간 포함)
    converted_pdf: bytes | None     # HWP/HWPX 를 변환한 PDF — 미리보기용으로 원본 옆에 저장 (그 외 None)


def preview_path(stored_path: str | Path, file_type: str) -> Path:
    """화면 미리보기에 쓸 파일. HWP 는 원본 옆의 변환 PDF 사이드카 (<uuid>.hwp → <uuid>.pdf)."""
    p = Path(stored_path)
    return p.with_suffix(".pdf") if file_type == "hwp" else p


def extract(data: bytes, kind: str, ai: AIService, cfg: dict, image_ocr: bool | None = None) -> Extracted:
    """페이지별 텍스트 추출. HWP 는 PDF 로 바꿔 같은 경로로 처리하고 변환본을 돌려준다.
    image_ocr: 글자가 있는 쪽의 그림도 영역 OCR 할지 (None 이면 config extract.image_ocr.enabled)"""
    ex = cfg.get("extract", {})
    min_chars = int(ex.get("min_text_chars", 20))
    dpi, max_side, max_pages = int(ex.get("render_dpi", 150)), int(ex.get("max_side", 1600)), int(ex.get("max_pages", 300))
    fx = ex.get("figure_fill", {}) or {}
    fig_on, fig_min, fig_max = bool(fx.get("enabled", True)), float(fx.get("min_area_ratio", 0.03)), int(fx.get("max_per_page", 8))
    fig_uncovered = float(fx.get("uncovered_ink_ratio", 0.25))
    t0 = time.perf_counter()
    pages: list[dict] = []
    models: list[str] = []                     # 실제로 쓴 OCR·그림 읽기 모델 (순서 유지)
    converted = None
    fig_jobs: list[bytes] = []                 # 그림 읽기 대기열 — 모든 쪽을 OCR 한 뒤 한꺼번에 (모델 전환 1번)

    def used(name: str):
        if name and name not in models:
            models.append(name)

    def queue_fig(png: bytes) -> str:
        fig_jobs.append(png)
        return _FIG.format(len(fig_jobs) - 1)

    def ocr_page(img: Image.Image, crop) -> str:
        """쪽 전체 OCR. 내용이 빈 큰 블록(그래프·도표 — 종류 무관)은 잘라서 그림 읽기 대기열로 (crop: 0~1000 좌표 → PNG).
        OCR 블록 밖에 잉크가 많이 남으면(모델이 그래프를 아예 건너뜀) 쪽 전체를 그림 읽기로 한 번 더."""
        png = _png(img, max_side)
        raw, name = ai.ocr(png)
        used(name)
        blocks = parse_blocks(raw)
        if not blocks or not fig_on:
            return clean_ocr_text(raw)
        parts, n, empties = [], 0, []
        for kind, box, content in blocks:
            area = (box[2] - box[0]) * (box[3] - box[1]) / 1e6 if box else 0
            if not clean_ocr_text(content).strip():
                empties.append(kind)
                if area >= fig_min and n < fig_max:
                    parts.append(queue_fig(crop(box)))
                    n += 1
                    continue
            parts.append(clean_ocr_text(content))
        miss = uncovered_ink(img, [b for _, b, _ in blocks if b])
        log.info("ocr blocks=%d 빈블록=%s 그림읽기=%d 블록밖잉크=%.0f%%", len(blocks),
                 ",".join(empties) or "-", n, miss * 100)
        if miss >= fig_uncovered:
            parts.append(queue_fig(png))
        return "\n".join(p for p in parts if p.strip())

    try:
        if kind == "hwp":
            # HWP/HWPX → PDF 바이트로 바꾼 뒤 아래 PDF 경로로 처리. 원본 kind 는 호출자가 보관.
            data, _manifest = to_pdf(data, ".hwpx" if data[:2] == b"PK" else ".hwp", cfg)
            converted, kind = data, "pdf"
        if kind == "pdf":
            try:
                doc = pymupdf.open(stream=data, filetype="pdf")
            except Exception as e:
                raise ExtractFailed(f"PDF 를 열 수 없음: {e}") from e
            with doc:
                if doc.needs_pass:
                    raise ExtractFailed("암호가 걸린 PDF")
                if doc.page_count > max_pages:                   # 일부만 처리하지 않는다 (HWP 는 변환본 쪽수 기준)
                    raise TooManyPages(doc.page_count, max_pages)
                st = pdf_layout.settings(cfg, image_ocr)
                repeats = pdf_layout.image_repeats(doc)
                for page in doc:
                    i = page.number
                    plan = pdf_layout.plan_page(page, repeats, st)
                    if plan.mode == "ocr_page":
                        pix = page.get_pixmap(dpi=dpi)
                        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                        R = page.rect

                        def crop(b, page=page, R=R):
                            r = pymupdf.Rect(R.x0 + R.width * b[0] / 1000, R.y0 + R.height * b[1] / 1000,
                                             R.x0 + R.width * b[2] / 1000, R.y0 + R.height * b[3] / 1000)
                            return pdf_layout.render_region(page, r, max_side)
                        pages.append({"page_no": i + 1, "text": ocr_page(img, crop), "source": "ocr"})
                        continue
                    text = plan.text
                    for r in plan.regions:                             # '그림 속 글자도 읽기': 그래프 영역 → 그림 읽기
                        text += "\n\n" + queue_fig(pdf_layout.render_region(page, r, max_side))
                    pages.append({"page_no": i + 1, "text": text.strip(), "source": "text_layer",
                                  "ocr_regions": 0, "blank": plan.mode == "blank"})
        else:
            try:
                im = Image.open(io.BytesIO(data))
            except (UnidentifiedImageError, OSError) as e:
                raise ExtractFailed(f"이미지를 열 수 없음: {e}") from e
            n = getattr(im, "n_frames", 1)
            if n > max_pages:
                raise TooManyPages(n, max_pages)
            for i in range(n):
                im.seek(i)
                frame = ImageOps.exif_transpose(im.copy()).convert("RGB")

                def crop(b, frame=frame):
                    w, h = frame.size
                    return _png(frame.crop((int(w * b[0] / 1000), int(h * b[1] / 1000),
                                            int(w * b[2] / 1000), int(h * b[3] / 1000))), max_side)
                pages.append({"page_no": i + 1, "text": ocr_page(frame, crop), "source": "ocr"})

        # 그림 읽기: 모아둔 그림을 한꺼번에 (실패해도 추출 전체는 계속 — 그 그림만 비움)
        results: dict[int, str] = {}
        for k, png in enumerate(fig_jobs):
            try:
                txt, name = ai.figure(png)
                used(name)
                results[k] = clean_figure_text(txt)
            except AppError as e:
                log.warning("그림 읽기 실패 (%d/%d): %s", k + 1, len(fig_jobs), e.detail or e)
                results[k] = ""
        for p in pages:
            filled = [0]

            def put(m):
                t = results.get(int(m.group(1)), "")
                if t:
                    filled[0] += 1
                    return f"[그림]\n{t}"
                return ""
            p["text"] = re.sub(r"\n{3,}", "\n\n", _FIG_RE.sub(put, p["text"])).strip()
            if p["source"] == "text_layer":
                p["ocr_regions"] = filled[0]
        if fig_jobs:
            log.info("figure fill jobs=%d filled=%d", len(fig_jobs), sum(1 for v in results.values() if v))
    except AppError:
        raise
    except Exception as e:
        log.exception("extract failed")
        raise ExtractFailed(str(e)) from e

    if not pages or not any(p["text"].strip() for p in pages):
        raise ExtractFailed("추출된 텍스트가 없음")
    return Extracted(pages, " + ".join(models) or None, time.perf_counter() - t0, converted)
