"""PDF 쪽 구조 분석 — OCR 을 어디에 쓸지 정한다 (모델 없이 PDF 내부 정보만 읽어 쪽당 수 ms).

판단 (쪽마다)
  1. 텍스트 레이어를 읽는다. 글자 사이 간격으로 띄어쓰기를 복원한다
     (rhwp 가 만든 PDF 는 공백 문자 없이 글자를 좌표에 찍어 '띄어쓰기'가 간격으로만 남는다)
  2. 텍스트 레이어가 깨졌으면(대체 문자·사용자 정의 영역 문자 비율이 높으면) → 쪽 전체 OCR
  3. 글자가 충분한 쪽(min_text_chars 이상) → 텍스트 레이어 사용
       + 쪽 안의 '큰' 이미지(그래프·캡처)만 그 영역을 잘라 OCR
         (작은 로고·아이콘, 여러 쪽에 반복되는 머리말 이미지, 이미 글자가 덮여 있는 이미지는 제외)
  4. 글자가 거의 없는 쪽 → 이미지나 도형이 있으면 쪽 전체 OCR(스캔·인포그래픽), 아무것도 없으면 빈 쪽(OCR 안 함)
참고: Datalab Marker 의 '텍스트 레이어 우선 + 필요한 곳만 OCR' 설계 (ARCHITECTURE D14)
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

_BROKEN = re.compile(r"[�-\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class PagePlan:
    mode: str                                   # text | ocr_page | blank
    text: str = ""
    regions: list[pymupdf.Rect] = field(default_factory=list)   # mode=text 일 때 추가로 OCR 할 이미지 영역
    reason: str = ""


def settings(cfg: dict, image_ocr: bool | None = None) -> dict:
    """image_ocr: 업로드 요청에서 정한 값이 있으면 설정 기본값보다 우선."""
    ex = cfg.get("extract", {})
    io = ex.get("image_ocr", {}) or {}
    return {
        "min_chars": int(ex.get("min_text_chars", 20)),
        "image_ocr": bool(io.get("enabled", False)),            # 기본 끔 — 업로드 때 문서별로 켤 수 있음
        "min_area": float(io.get("min_area_ratio", 0.02)),      # 쪽 넓이 대비 (2%)
        "min_side": float(io.get("min_side_pt", 40)),            # 짧은 변 최소 (pt)
        "repeat_pages": int(io.get("repeat_pages", 3)),          # 이만큼 이상 쪽에 같은 이미지 → 머리말·로고로 보고 제외
        "covered_chars": int(io.get("covered_chars", 20)),       # 이미지 영역 안에 이미 이만큼 글자가 있으면 제외
        "max_regions": int(io.get("max_regions_per_page", 8)),
        "broken_ratio": float(ex.get("broken_text_ratio", 0.1)),
    } | ({"image_ocr": bool(image_ocr)} if image_ocr is not None else {})


def page_text(page: pymupdf.Page, gap_ratio: float = 0.25) -> str:
    """텍스트 레이어 + 띄어쓰기 복원. 글자 사이 간격이 글자 크기의 gap_ratio 보다 크면 공백을 넣는다.
    원래 공백 문자가 있는 일반 PDF 는 그대로 (공백을 두 번 넣지 않음)."""
    blocks_out = []
    for b in page.get_text("rawdict").get("blocks", []):
        if b.get("type") != 0:
            continue
        lines_out = []
        for line in b.get("lines", []):
            horizontal = abs(line.get("dir", (1, 0))[1]) < 0.1
            out, prev = [], None
            for span in line.get("spans", []):
                size = span.get("size") or 10
                for ch in span.get("chars", []):
                    c = ch["c"]
                    if (horizontal and prev is not None and c != " " and prev[0] != " "
                            and ch["bbox"][0] - prev[1] > gap_ratio * size):
                        out.append(" ")
                    out.append(c)
                    prev = (c, ch["bbox"][2])
            s = "".join(out).strip()
            if s:
                lines_out.append(s)
        if lines_out:
            blocks_out.append("\n".join(lines_out))
    return "\n".join(blocks_out).strip()


def image_repeats(doc: pymupdf.Document) -> Counter:
    """같은 이미지(내용 해시)가 몇 쪽에 나오는지 — 머리말 배너·로고 판별용."""
    seen: Counter = Counter()
    for page in doc:
        seen.update({i["digest"] for i in page.get_image_info(hashes=True)})
    return seen


def _chars(s: str) -> int:
    return len(re.sub(r"\s", "", s))


def plan_page(page: pymupdf.Page, repeats: Counter, st: dict) -> PagePlan:
    text = page_text(page)
    n = _chars(text)
    rect = page.rect
    images = page.get_image_info(hashes=True)

    if n >= st["min_chars"]:
        if len(_BROKEN.findall(text)) / n > st["broken_ratio"]:
            return PagePlan("ocr_page", reason="텍스트 레이어 깨짐")
        regions: list[tuple[float, pymupdf.Rect]] = []
        if st["image_ocr"]:
            for im in images:
                r = pymupdf.Rect(im["bbox"]) & rect                 # 쪽 밖으로 나간 부분은 자름
                if r.is_empty:
                    continue
                area = r.width * r.height / (rect.width * rect.height)
                if area < st["min_area"] or min(r.width, r.height) < st["min_side"]:
                    continue                                        # 로고·아이콘
                if repeats[im["digest"]] >= st["repeat_pages"]:
                    continue                                        # 머리말 배너 등 반복 이미지
                if _chars(page.get_textbox(r)) >= st["covered_chars"]:
                    continue                                        # 이미 글자가 덮인 이미지 (OCR 된 스캔 PDF 등)
                if any(abs(r.x0 - o.x0) < 1 and abs(r.y0 - o.y0) < 1 for _, o in regions):
                    continue                                        # 같은 자리 중복
                regions.append((area, r))
        regions.sort(key=lambda x: -x[0])
        picked = sorted((r for _, r in regions[: st["max_regions"]]), key=lambda r: (r.y0, r.x0))   # 읽는 순서
        return PagePlan("text", text=text, regions=picked)

    if images or len(page.get_drawings()) >= 5:
        return PagePlan("ocr_page", reason="글자 없음 + 이미지·도형")    # 스캔본·인포그래픽
    return PagePlan("blank", text=text, reason="빈 쪽")


def render_region(page: pymupdf.Page, r: pymupdf.Rect, max_side: int, dpi: int = 200) -> bytes:
    """이미지 영역만 잘라 PNG 로 (긴 변이 max_side 를 넘지 않게)."""
    zoom = min(dpi / 72, max_side / max(r.width, r.height))
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=r).tobytes("png")
