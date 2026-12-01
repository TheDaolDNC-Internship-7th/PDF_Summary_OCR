"""페이지 라우팅: fast(CPU 텍스트 경로) vs vlm (bench·backend 공용).

Datalab식 하이브리드: 깨끗한 디지털 페이지는 텍스트 레이어로 CPU 처리하고,
스캔·이미지·글자 없는 페이지만 VLM 으로 보낸다.
"""
from __future__ import annotations

import re
import statistics

FAST_MIN_CHARS = 100   # 공백 제외 글자 수 기준 (코퍼스 실측으로 정함)
FAST_MAX_IMG_COVERAGE = 0.25   # 래스터 이미지 면적 비율 상한 (도표 페이지는 VLM 으로)
TITLE_SIZE_RATIO = 1.15   # 본문 대비 이 배 크면 제목 (코퍼스: 13pt vs 11pt)

_WS = re.compile(r"\s+")
_NUMBERED_HEAD = re.compile(r"^\d+(\.\d+)*\.?\s+\S.{0,60}$")


def text_chars(text: str) -> int:
    """공백 제외 글자 수."""
    return len(_WS.sub("", text or ""))


def image_coverage(page) -> float:
    """페이지 면적 중 래스터 이미지 차지 비율 (0~1). PyMuPDF 페이지 객체."""
    area = page.rect.width * page.rect.height
    if not area:
        return 0.0
    total = 0.0
    try:
        for x in page.get_images(full=True):
            r = page.get_image_bbox(x)
            total += r.width * r.height
    except ValueError:
        pass
    return min(1.0, total / area)


def classify_page(*, chars: int, img_coverage: float = 0.0) -> str:
    """'fast' | 'vlm'. 글자가 충분하고 그림이 적으면 fast (표 포함 — 텍스트가 정확하므로)."""
    if chars < FAST_MIN_CHARS or img_coverage >= FAST_MAX_IMG_COVERAGE:
        return "vlm"
    return "fast"


def _reading_order(lines: list[tuple]) -> list[tuple]:
    """위→아래, 같은 줄은 왼쪽→오른쪽. (다단 컬럼 판별은 v2 — 현재 코퍼스는 1단)."""
    bands: list[list[tuple]] = []
    for ln in sorted(lines, key=lambda b: b[1]):
        if bands and abs(ln[1] - bands[-1][0][1]) <= 10:
            bands[-1].append(ln)
        else:
            bands.append([ln])
    return [b for band in bands for b in sorted(band, key=lambda b: b[0])]


def _join_spans(spans: list[dict]) -> str:
    """조각들을 x 순서로 이어 붙인다. 벌어진 조각 사이만 띄운다."""
    out: list[str] = []
    prev = None
    for s in sorted(spans, key=lambda s: s["bbox"][0]):
        if prev is not None and s["bbox"][0] - prev[2] > 0.25 * s.get("size", 12):
            out.append(" ")
        out.append(s.get("text", ""))
        prev = s["bbox"]
    return "".join(out).strip()


def page_tables(page) -> list[tuple]:
    """표 선으로 그린 표 영역 (PyMuPDF find_tables). 실패하면 []."""
    try:
        return [t.bbox for t in page.find_tables().tables]
    except Exception:
        return []


def fast_blocks(page) -> list[dict] | None:
    """PyMuPDF 텍스트 레이어 → [{type, text, bbox}]. bbox 는 0~1000 (VLM 과 동일).

    줄 단위로 읽어 위→아래로 정렬하고, 띄어진 곳에서 문단 블록으로 묶는다.
    글자가 큰 줄은 제목으로 분리하고, 표 선 안 블록은 table 종류로 표시한다 (셀 구조 복원은 v2).
    """
    lines = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type", 0) != 0:
            continue
        for ln in b.get("lines", []):
            text = _join_spans(ln.get("spans", []))
            if text:
                x0, y0, x1, y1 = ln["bbox"]
                size = max((s.get("size", 0) or 0) for s in ln.get("spans", [])) or 0
                lines.append((x0, y0, x1, y1, text, size))
    return blocks_from_lines(lines, page.rect.width, page.rect.height, page_tables(page))


def blocks_from_lines(lines: list[tuple], W: float, H: float, tables: list[tuple]) -> list[dict] | None:
    """줄 [(x0, y0, x1, y1, 글자, 글자 크기)] → 읽기 순서 블록 [{type, text, bbox(0~1000)}].
    줄을 만드는 방법(띄어쓰기 복원 등)은 호출자가 정한다 — backend pdf_layout 이 글자 간격 기반 줄을 넘긴다."""
    def norm(r) -> list[int]:
        return [round(r[0] / W * 1000), round(r[1] / H * 1000),
                round(r[2] / W * 1000), round(r[3] / H * 1000)]

    if not lines:
        return None
    sizes = [s for _, _, _, _, _, s in lines if s > 0]
    body = statistics.median(sizes) if sizes else 0

    def _is_title(text: str, size: float) -> bool:
        if body > 0 and size > body * TITLE_SIZE_RATIO:
            return True
        return bool(_NUMBERED_HEAD.match(text))   # "1. 추진 배경" · "3.1 기술 스택"

    groups: list[list[tuple]] = []
    for ln in _reading_order(lines):
        is_title = _is_title(ln[4], ln[5])
        prev_title = bool(groups) and _is_title(groups[-1][-1][4], groups[-1][-1][5])
        gap = ln[1] - groups[-1][-1][3] if groups else 0
        prev_h = groups[-1][-1][3] - groups[-1][-1][1] if groups else 0
        if groups and not is_title and not prev_title and gap <= 0.8 * max(prev_h, 1):
            groups[-1].append(ln)
        else:
            groups.append([ln])
    out = []
    for g in groups:
        x0 = min(l[0] for l in g)
        y0 = min(l[1] for l in g)
        x1 = max(l[2] for l in g)
        y1 = max(l[3] for l in g)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        in_table = any(t[0] <= cx <= t[2] and t[1] <= cy <= t[3] for t in tables)
        is_title = all(_is_title(l[4], l[5]) for l in g)
        out.append({"type": "table" if in_table else ("title" if is_title else "text"),
                    "text": " ".join(l[4] for l in g), "bbox": norm((x0, y0, x1, y1))})
    return out or None
