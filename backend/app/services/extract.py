"""업로드 검증 + 텍스트 추출 (FR-01, FR-03, FR-04, NFR-06).

PDF: 쪽마다 구조를 분석해(pdf_layout) 텍스트 레이어를 먼저 쓰고(FR-03), OCR(FR-04)은 필요한 곳에만 —
     글자 없는 스캔·인포그래픽 쪽은 쪽 전체, 글자가 있는 쪽은 큰 그림 영역만('그림 속 글자도 읽기'), 빈 쪽은 건너뜀.
이미지(PNG/JPEG/TIFF): 전부 OCR. 여러 장짜리 TIFF 는 장마다 한 페이지.
HWP/HWPX: rhwp 로 PDF 변환 뒤 PDF 경로로 처리 (추출 결과는 변환본 기준).
Office(docx/xlsx/pptx/doc/xls/ppt): LibreOffice 로 PDF 변환 뒤 PDF 경로로 처리.

결과는 쪽마다 블록 [{type, text, bbox(0~1000)}] (화면의 종류 표시·표·미리보기 겹쳐 보기)과,
블록을 '[종류] 내용' 으로 이은 text (요약·검색용). 블록이 없는 쪽(빈 쪽·레이아웃 없는 OCR)은 blocks=None.
그림 읽기(ARCHITECTURE D15·D17): OCR 이 내용 없이 남긴 큰 블록·그림 영역을 잘라 ai.figure(Surya)로 한 번씩 읽는다.
모든 쪽을 처리한 뒤 한꺼번에 (llama-server 동시 1개 → 모델 전환 1번).
"""
from __future__ import annotations

import html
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
from . import office
from . import pdf_layout
from .surya import _html_tables, parse_surya_blocks

from model_bench.text_blocks import BLOCK_LABELS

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
    ".docx": [b"PK\x03\x04"],                        # Office Open XML = ZIP (내부는 _is_office_xml 로 2차 확인)
    ".xlsx": [b"PK\x03\x04"],
    ".pptx": [b"PK\x03\x04"],
    ".doc": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],    # 구형 Office = OLE 복합 문서
    ".xls": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
    ".ppt": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
}

_OFFICE_XML_MARKERS = {
    ".docx": "word/document.xml",
    ".xlsx": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml",
}


def _is_hwpx(data: bytes) -> bool:
    """ZIP 안에 HWPX 표시(mimetype + Contents/content.hpf)가 있는지 (실샘플 확인)."""
    try:
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    except zipfile.BadZipFile:
        return False
    return "mimetype" in names and any("content.hpf" in n for n in names)


def _is_office_xml(data: bytes, ext: str) -> bool:
    """ZIP 안에 종류별 핵심 부품이 있는지 (docx/xlsx/pptx 서로 뒤바뀐 파일 판별)."""
    try:
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    except zipfile.BadZipFile:
        return False
    return _OFFICE_XML_MARKERS[ext] in names


def validate(data: bytes, filename: str, cfg: dict) -> str:
    """통과하면 'pdf' | 'image' | 'hwp' | 'office' 반환."""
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
    if ext in _OFFICE_XML_MARKERS and not _is_office_xml(data, ext):
        raise InvalidFileType(f"{ext} 내부 구조가 아님 (다른 종류의 zip)")
    if ext == ".pdf":
        return "pdf"
    if ext in (".hwp", ".hwpx"):
        return "hwp"
    if ext in office.OFFICE_EXTS:
        return "office"
    return "image"


# --------------------------------------------------------------- OCR 결과 정리
_REF = re.compile(r"<\|ref\|>.*?<\|/ref\|>", re.S)
_DET = re.compile(r"<\|det\|>(.*?)<\|/det\|>", re.S)
# <BLOCK>종류[x0, y0, x1, y1]<FORK>내용 — 종류 뒤에 <LEVEL1> 같은 제목 단계가 붙기도 한다 (고해상도 입력에서 확인)
_BLOCK = re.compile(r"<BLOCK>\s*[A-Za-z_]+\s*(?:<LEVEL\d+>)?\s*\[[^\]]*\]\s*(<FORK>)?")
_TAGS = re.compile(r"<\|[^|>]*\|>|</?(PAGE|BLOCK|FORK)>|</?LEVEL\d+>")
_BLOCK_HEAD = re.compile(r"<BLOCK>\s*([A-Za-z_]+)\s*(?:<LEVEL\d+>)?\s*\[([^\]]*)\]\s*(?:<FORK>)?")
_REF_HEAD = re.compile(r"<\|ref\|>\s*([^<|]+?)\s*<\|/ref\|>")
_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")
_STRUCT_TAGS = re.compile(r"</?(?:table|td|tr|th|br|hr)[^>]*>", re.I)
_SURYA = re.compile(r"<\|[A-Za-z][A-Za-z0-9 _-]*\|>\s*<\|\d+\|>")       # Surya 출력 표시 (<|Table|><|x1|>…)


def clean_ocr_text(raw: str) -> str:
    """OCR 모델의 레이아웃 표시(블록 종류·좌표·특수 토큰)를 지우고 줄바꿈은 유지."""
    t = _REF.sub("", raw or "")
    t = _DET.sub("", t)
    t = _BLOCK.sub("", t)
    t = _TAGS.sub("", t)
    t = html.unescape(_STRUCT_TAGS.sub(" ", t))
    lines = [ln.rstrip() for ln in t.splitlines()]
    t = "\n".join(lines).strip()
    return re.sub(r"\n{3,}", "\n\n", t)


def _bbox(s: str) -> list[int] | None:
    nums = _NUM.findall(s or "")
    return [int(float(n)) for n in nums[:4]] if len(nums) >= 4 else None


_TABLE_HTML = re.compile(r"<table[^>]*>.*?</table>", re.S | re.I)


def _block_content(s: str) -> str:
    """블록 내용 정리. HTML 표(<table>)는 마크다운 표로 바꿔 화면이 표로 그리게 한다."""
    if "<table" not in (s or "").lower():
        return clean_ocr_text(s)
    parts, pos = [], 0
    for m in _TABLE_HTML.finditer(s):
        parts.append(clean_ocr_text(s[pos:m.start()]))
        md = _html_tables(m.group(0), mark_missing=False)
        parts.append(md[0] if md else clean_ocr_text(m.group(0)))
        pos = m.end()
    parts.append(clean_ocr_text(s[pos:]))
    return "\n".join(p for p in parts if p)


def parse_ocr_blocks(raw: str) -> list[dict] | None:
    """OCR 출력의 블록 [{type, text, bbox}]. 레이아웃 표시가 없으면(범용 비전 모델) None.
    - Unlimited-OCR-2: <PAGE>? <BLOCK>종류[x1,y1,x2,y2]<FORK>내용 … (내용이 빈 그림 블록도 위치와 함께 남긴다)
    - DeepSeek-OCR 계열: <|ref|>종류<|/ref|><|det|>[[x1,y1,x2,y2]]<|/det|>내용 …"""
    if not raw:
        return None
    heads = [(m.start(), m.end(), m.group(1).lower(), _bbox(m.group(2))) for m in _BLOCK_HEAD.finditer(raw)]
    if not heads and "<|ref|>" in raw:
        for m in _REF_HEAD.finditer(raw):
            det = _DET.search(raw, m.end())
            nxt = raw.find("<|ref|>", m.end())
            box = _bbox(det.group(1)) if det and (nxt < 0 or det.start() < nxt) else None
            heads.append((m.start(), m.end() if not det or (0 <= nxt < det.start()) else det.end(),
                          (m.group(1) or "text").strip().lower(), box))
    if not heads:
        return None
    blocks: list[dict] = []
    first = clean_ocr_text(raw[:heads[0][0]])
    if first:
        blocks.append({"type": "text", "text": first, "bbox": None})
    for i, (_, e, typ, box) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(raw)
        content = _block_content(raw[e:end])
        if content or box is not None:
            blocks.append({"type": typ or "text", "text": content, "bbox": box})
    return merge_overlapping_blocks(blocks) or None


def _box_area(bb) -> float:
    try:
        return max(0.0, bb[2] - bb[0]) * max(0.0, bb[3] - bb[1])
    except (TypeError, IndexError):
        return 0.0


def _inside_frac(inner, outer) -> float:
    """inner 면적 중 outer 안에 든 비율 (0~1). 좌표 하나라도 깨졌으면 0."""
    try:
        ix0, iy0 = max(inner[0], outer[0]), max(inner[1], outer[1])
        ix1, iy1 = min(inner[2], outer[2]), min(inner[3], outer[3])
    except (TypeError, IndexError):
        return 0.0
    base = _box_area(inner)
    if base <= 0 or ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    return (ix1 - ix0) * (iy1 - iy0) / base


def _iou(a, b) -> float:
    """두 박스의 IoU (0~1)."""
    try:
        ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
        ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    except (TypeError, IndexError):
        return 0.0
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    union = _box_area(a) + _box_area(b) - inter
    return inter / union if union > 0 else 0.0


_FIGURE_TYPES = frozenset({"image", "figure", "chart", "picture"})


def merge_overlapping_blocks(blocks: list[dict]) -> list[dict]:
    """겹치는 박스를 합친다 (OCR 모델이 뱉은 둥지 박스 정리용).
    - 포함(95% 이상): 안쪽 글이 바깥 글의 부분문자열이면 안쪽을 버린다.
      빈 안쪽은 내용이 있는 바깥에 흡수. 표 블록은 건드리지 않는다(마크다운 보존).
      빈 그림 바깥 + 글 안쪽은 둘 다 둔다(그림 읽기 신호 + 내용).
    - 절반 이상 겹침(IoU 0.6, 표 제외): 합집합 박스 하나로 합친다.
    bbox 없는 블록은 순서대로 둔다."""
    if not blocks:
        return blocks
    out: list[dict] = []
    for b in blocks:
        bb = b.get("bbox")
        if not bb or _box_area(bb) <= 0:
            out.append(b)
            continue
        placed = False
        for o in out:
            ob = o.get("bbox")
            if not ob or _box_area(ob) <= 0:
                continue
            o_text, b_text = _norm(o.get("text")), _norm(b.get("text"))
            if _inside_frac(bb, ob) >= 0.95 and o.get("type") != "table" and b.get("type") != "table":
                if b_text and o_text and b_text in o_text:
                    placed = True                       # 바깥이 이미 품음
                    break
                if not b_text and b.get("type") not in _FIGURE_TYPES and o_text:
                    placed = True                       # 빈 글 조각은 흡수 (빈 그림은 신호라 둠)
                    break
                if not o_text and o.get("type") not in ("image", "figure", "chart", "picture"):
                    o.update(text=b.get("text"), bbox=bb)   # 빈 텍스트 껍데기는 내용으로 교체
                    placed = True
                    break
                continue                                # 빈 그림 바깥·표는 따로 둠
            if (_inside_frac(ob, bb) >= 0.95 and o.get("type") != "table" and b.get("type") != "table"
                    and o.get("type") not in _FIGURE_TYPES):
                if not o_text or (b_text and o_text in b_text):
                    o.update(text=b.get("text"), bbox=bb, type=b.get("type") or o.get("type"))
                    placed = True                       # 안쪽이 더 알차면 교체
                    break
                continue
            if _iou(bb, ob) >= 0.6 and o.get("type") != "table" and b.get("type") != "table":
                ux0, uy0 = min(bb[0], ob[0]), min(bb[1], ob[1])
                ux1, uy1 = max(bb[2], ob[2]), max(bb[3], ob[3])
                if o_text and b_text and b_text not in o_text and o_text not in b_text:
                    o["text"] = (o.get("text") or "") + "\n" + (b.get("text") or "")
                elif b_text and len(b_text) > len(o_text):
                    o["text"] = b.get("text")
                o["bbox"] = [ux0, uy0, ux1, uy1]
                placed = True                           # 합집합 하나로
                break
        if not placed:
            out.append(b)
    return out


def format_blocks_text(blocks: list[dict]) -> str:
    """블록 → 요약·검색용 '[종류] 내용' 텍스트 (여러 줄·표는 표시를 윗줄에). 글자 없는 블록은 넣지 않는다."""
    out = []
    for b in blocks:
        text = (b.get("text") or "").strip()
        if not text:
            continue
        label = BLOCK_LABELS.get((b.get("type") or "").lower(), b.get("type") or "본문")
        out.append(f"[{label}]\n{text}" if "\n" in text else f"[{label}] {text}")
    return "\n\n".join(out)


# 그림 읽기 모델이 '읽을 글자가 없다'고 답한 경우 (Surya 가 없을 때 쓰는 범용 비전 모델 대비)
_NO_TEXT = re.compile(r"^\s*\(?\s*없음\s*\)?\s*$|보이지 않습니다|포함되어 있지 않|확인할 수 없습니다|읽을 수 있는 (글자|텍스트)가 없")


def clean_figure_text(t: str) -> str:
    """범용 비전 모델 답 정리: 마크다운 강조·글머리표·이스케이프를 걷어낸다 (마크다운 표는 화면이 표로 그리므로 유지).
    '글자 없음' 답은 빈 문자열."""
    if _NO_TEXT.search((t or "").strip()[:200]):
        return ""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t or "")
    t = re.sub(r"^\s*[*•]\s+", "- ", t, flags=re.M)
    t = re.sub(r"\\([*_#\[\]()-])", r"\1", t)                      # 마크다운 이스케이프 \* → *
    return re.sub(r"\n{3,}", "\n\n", "\n".join(ln.rstrip() for ln in t.splitlines())).strip()


def _norm(t: str) -> str:
    return re.sub(r"\s+", "", t or "").lower()


def read_figure(raw: str, rect: list[float], page_blocks: list[dict]) -> list[dict]:
    """그림 읽기 결과 → 그 자리에 넣을 블록들 (좌표는 쪽 기준 0~1000, rescued=True: 화면 '그림 판독' 표시).
    Surya 형식이면 종류별 블록(표는 마크다운), 아니면 글 한 덩어리. 쪽에 이미 있는 글과 같은 조각은 뺀다."""
    if _SURYA.search(raw or ""):
        kids = parse_surya_blocks(raw, rect)
    else:
        t = clean_figure_text(raw)
        kids = [{"type": "image", "text": t, "bbox": [round(v) for v in rect]}] if t else []
    seen = {_norm(b.get("text")) for b in page_blocks if b.get("text")}
    out = []
    for k in kids:
        n = _norm(k["text"])
        if n and n not in seen:
            seen.add(n)
            out.append({**k, "rescued": True})
    return merge_overlapping_blocks(out)


def uncovered_ink(img: Image.Image, boxes: list) -> float:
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
    pages: list[dict]               # [{page_no, text, source, blocks, ...}] (blocks: 없으면 None)
    ocr_model: str | None           # 실제 쓴 OCR·그림 읽기 모델 (' + ' 로 이음, OCR 이 없으면 None)
    took: float                     # 소요 초 (HWP 는 변환 시간 포함)
    converted_pdf: bytes | None     # HWP/HWPX 를 변환한 PDF — 미리보기용으로 원본 옆에 저장 (그 외 None)


def preview_path(stored_path: str | Path, file_type: str) -> Path:
    """화면 미리보기에 쓸 파일. HWP·Office 는 원본 옆의 변환 PDF 사이드카 (<uuid>.hwp → <uuid>.pdf)."""
    p = Path(stored_path)
    return p.with_suffix(".pdf") if file_type in ("hwp", "office") else p


class _FigJob(NamedTuple):
    page: dict                      # 결과를 넣을 쪽
    block: dict                     # 바꿀 블록 (내용 빈 그림 블록 또는 쪽 전체 자리표시)
    png: bytes
    rect: list[float]               # 잘라낸 범위 (쪽 기준 0~1000) — Surya 좌표를 쪽 기준으로 되돌릴 때


def extract(data: bytes, kind: str, ai: AIService, cfg: dict, image_ocr: bool | None = None,
            on_progress=None) -> Extracted:
    """페이지별 텍스트 추출. HWP 는 PDF 로 바꿔 같은 경로로 처리하고 변환본을 돌려준다.
    image_ocr: 글자가 있는 쪽의 그림도 읽을지 (None 이면 config extract.image_ocr.enabled)
    on_progress: 진행 콜백 {"page", "pages", "step"} — step: convert|text|ocr|figures (figures 는 page/pages 가 그림 번호)"""
    ex = cfg.get("extract", {})
    dpi, max_side, max_pages = int(ex.get("render_dpi", 150)), int(ex.get("max_side", 1600)), int(ex.get("max_pages", 300))
    fx = ex.get("figure_fill", {}) or {}
    fig_on, fig_min, fig_max = bool(fx.get("enabled", True)), float(fx.get("min_area_ratio", 0.03)), int(fx.get("max_per_page", 8))
    fig_uncovered = float(fx.get("uncovered_ink_ratio", 0.25))
    crop_dpi, pad = int(fx.get("crop_dpi", 300)), float(fx.get("crop_pad", 0.02))
    t0 = time.perf_counter()
    pages: list[dict] = []
    models: list[str] = []                     # 실제로 쓴 OCR·그림 읽기 모델 (순서 유지)
    converted = None
    jobs: list[_FigJob] = []

    def used(name: str):
        if name and name not in models:
            models.append(name)

    def emit(page: int, total: int, step: str) -> None:
        if on_progress is None:
            return
        try:
            on_progress({"page": page, "pages": total, "step": step})
        except Exception as e:                  # 진행 알림 실패가 추출을 막지 않게
            log.warning("progress callback failed: %s", e)

    def ocr_page(pg: dict, img: Image.Image, crop) -> None:
        """쪽 전체 OCR → pg 에 blocks·text. 내용이 빈 큰 블록(그래프·도표 — 종류 무관)은 잘라서 그림 읽기 대기열로.
        OCR 블록 밖에 잉크가 많이 남으면(모델이 그래프를 아예 건너뜀) 쪽 전체를 그림 읽기로 한 번 더.
        crop(box) → (PNG, 실제로 자른 범위 0~1000)."""
        png = _png(img, max_side)
        raw, name = ai.ocr(png)
        used(name)
        blocks = parse_ocr_blocks(raw)
        pg["blocks"], pg["text"] = blocks, clean_ocr_text(raw)
        if not blocks or not fig_on:
            return
        n, empties = 0, []
        for b in blocks:
            box = b["bbox"]
            if b["text"] or not box:
                continue
            empties.append(b["type"])
            if (box[2] - box[0]) * (box[3] - box[1]) / 1e6 >= fig_min and n < fig_max:
                jobs.append(_FigJob(pg, b, *crop(box)))
                n += 1
        miss = uncovered_ink(img, [b["bbox"] for b in blocks if b["bbox"]])
        log.info("ocr blocks=%d 빈블록=%s 그림읽기=%d 블록밖잉크=%.0f%%", len(blocks), ",".join(empties) or "-", n, miss * 100)
        if miss >= fig_uncovered:
            whole = {"type": "image", "text": "", "bbox": None, "whole": True}
            blocks.append(whole)
            jobs.append(_FigJob(pg, whole, png, [0.0, 0.0, 1000.0, 1000.0]))

    try:
        if kind == "hwp":
            emit(0, 0, "convert")
            # HWP/HWPX → PDF 바이트로 바꾼 뒤 아래 PDF 경로로 처리. 원본 kind 는 호출자가 보관.
            data, _manifest = to_pdf(data, ".hwpx" if data[:2] == b"PK" else ".hwp", cfg)
            converted, kind = data, "pdf"
        if kind == "office":
            emit(0, 0, "convert")
            # Office → PDF 바이트로 바꾼 뒤 아래 PDF 경로로 처리. 원본 kind 는 호출자가 보관.
            # 종류(docx/xlsx/pptx/doc/xls/ppt)는 office.to_pdf 가 내용으로 판별. 변환 전에 글꼴을 보편 한글 글꼴로 통일.
            data, _manifest = office.to_pdf(data, office.sniff_suffix(data), cfg)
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
                total = doc.page_count
                for page in doc:
                    i = page.number
                    plan = pdf_layout.plan_page(page, repeats, st)
                    if plan.mode == "ocr_page":
                        emit(i + 1, total, "ocr")
                        pix = page.get_pixmap(dpi=dpi)
                        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

                        def crop(box, page=page):
                            r, rect = pdf_layout.box_rect(page, box, pad)
                            return pdf_layout.render_region(page, r, max_side, crop_dpi), rect
                        pg = {"page_no": i + 1, "source": "ocr"}
                        ocr_page(pg, img, crop)
                        pages.append(pg)
                        continue
                    emit(i + 1, total, "text")
                    pg = {"page_no": i + 1, "text": plan.text, "source": "text_layer", "blocks": plan.blocks,
                          "ocr_regions": 0, "blank": plan.mode == "blank"}
                    for b in plan.blocks or []:
                        if b.pop("region", False):                    # '그림 속 글자도 읽기': 그래프 영역 → 그림 읽기
                            r, rect = pdf_layout.box_rect(page, b["bbox"], pad)
                            jobs.append(_FigJob(pg, b, pdf_layout.render_region(page, r, max_side, crop_dpi), rect))
                    if plan.blocks:
                        pg["text"] = format_blocks_text(plan.blocks)
                    pages.append(pg)
        else:
            try:
                im = Image.open(io.BytesIO(data))
            except (UnidentifiedImageError, OSError) as e:
                raise ExtractFailed(f"이미지를 열 수 없음: {e}") from e
            n = getattr(im, "n_frames", 1)
            if n > max_pages:
                raise TooManyPages(n, max_pages)
            for i in range(n):
                emit(i + 1, n, "ocr")
                im.seek(i)
                frame = ImageOps.exif_transpose(im.copy()).convert("RGB")

                def crop(box, frame=frame):
                    w, h = frame.size
                    f = [max(0.0, box[0] / 1000 - pad), max(0.0, box[1] / 1000 - pad),
                         min(1.0, box[2] / 1000 + pad), min(1.0, box[3] / 1000 + pad)]
                    part = frame.crop((int(w * f[0]), int(h * f[1]), int(w * f[2]), int(h * f[3])))
                    return _png(part, max_side), [v * 1000 for v in f]
                pg = {"page_no": i + 1, "source": "ocr"}
                ocr_page(pg, frame, crop)
                pages.append(pg)

        # 그림 읽기: 모아둔 그림을 한꺼번에 한 번씩 (실패해도 추출 전체는 계속 — 그 그림만 빈 채로)
        filled = 0
        for k, job in enumerate(jobs):
            emit(k + 1, len(jobs), "figures")
            try:
                raw, name = ai.figure(job.png)
                used(name)
                kids = read_figure(raw, job.rect, job.page["blocks"])
            except AppError as e:
                log.warning("그림 읽기 실패 (%d/%d): %s", k + 1, len(jobs), e.detail or e)
                kids = []
            blocks = job.page["blocks"]
            at = next(i for i, b in enumerate(blocks) if b is job.block)
            if kids:
                filled += 1
                if job.page["source"] == "text_layer":
                    job.page["ocr_regions"] += 1
                if job.block.get("whole"):                         # 쪽 전체 다시 읽기: Surya 블록을 그대로 (쪽 기준 좌표)
                    blocks[at:at + 1] = kids
                else:                                              # 그림 블록은 남겨 그 안의 글을 담고, 표는 바로 뒤 표 블록으로
                    texts = [k["text"] for k in kids if k["type"] != "table"]
                    keep = [job.block] if texts else []
                    if texts:
                        job.block.update(text="\n".join(texts), rescued=True)
                    blocks[at:at + 1] = keep + [k for k in kids if k["type"] == "table"]
            elif job.block.get("whole"):
                del blocks[at]                                     # 쪽 전체 다시 읽기가 아무것도 못 찾음 → 자리표시 제거
        for p in pages:
            if p.get("blocks"):
                for b in p["blocks"]:
                    b.pop("whole", None)
                p["text"] = format_blocks_text(p["blocks"])
        if jobs:
            log.info("figure fill jobs=%d filled=%d", len(jobs), filled)
    except AppError:
        raise
    except Exception as e:
        log.exception("extract failed")
        raise ExtractFailed(str(e)) from e

    if not pages or not any(p["text"].strip() for p in pages):
        raise ExtractFailed("추출된 텍스트가 없음")
    return Extracted(pages, " + ".join(models) or None, time.perf_counter() - t0, converted)
