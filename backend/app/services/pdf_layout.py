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
텍스트 레이어 쪽은 블록 [{type: title|text|table|image, text, bbox(0~1000)}] 으로도 돌려준다 (읽기 순서·제목·표 —
묶는 규칙은 model_bench.routing.blocks_from_lines, v0.14 ojh-sub 에서 가져옴. 줄 글자는 여기의 띄어쓰기 복원본).
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pymupdf

from model_bench.routing import blocks_from_lines

log = logging.getLogger("pdfbrief.pdf_layout")
_TABLE_WORKER_TIMEOUT = 60

_BROKEN = re.compile(r"[�-\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class PagePlan:
    mode: str                                   # text | ocr_page | blank
    text: str = ""
    regions: list[pymupdf.Rect] = field(default_factory=list)   # mode=text 일 때 추가로 그림 읽기 할 이미지 영역
    reason: str = ""
    blocks: list[dict] | None = None            # mode=text: 읽기 순서 블록 (regions 는 image 블록으로 끼워 넣음)


def settings(cfg: dict, image_ocr: bool | None = None) -> dict:
    """image_ocr: 업로드 요청에서 정한 값이 있으면 설정 기본값보다 우선."""
    ex = cfg.get("extract", {})
    io = ex.get("image_ocr", {}) or {}
    return {
        "min_chars": int(ex.get("min_text_chars", 20)),
        "image_ocr": bool(io.get("enabled", True)),             # 기본 켬 (v0.16) — 업로드 폼 image_ocr=false 로 문서별로 끌 수 있음
        "min_area": float(io.get("min_area_ratio", 0.02)),      # 쪽 넓이 대비 (2%)
        "min_side": float(io.get("min_side_pt", 40)),            # 짧은 변 최소 (pt)
        "repeat_pages": int(io.get("repeat_pages", 3)),          # 이만큼 이상 쪽에 같은 이미지 → 머리말·로고로 보고 제외
        "covered_chars": int(io.get("covered_chars", 20)),       # 이미지 영역 안에 이미 이만큼 글자가 있으면 제외
        "max_regions": int(io.get("max_regions_per_page", 8)),
        "broken_ratio": float(ex.get("broken_text_ratio", 0.1)),
    } | ({"image_ocr": bool(image_ocr)} if image_ocr is not None else {})


def page_lines(page: pymupdf.Page, gap_ratio: float = 0.25) -> list[list[tuple]]:
    """텍스트 레이어 줄 + 띄어쓰기 복원 → PyMuPDF 블록별 [(x0, y0, x1, y1, 글자, 글자 크기)].
    글자 사이 간격이 글자 크기의 gap_ratio 보다 크면 공백을 넣는다 (원래 공백이 있는 PDF 는 그대로)."""
    out_blocks = []
    for b in page.get_text("rawdict").get("blocks", []):
        if b.get("type") != 0:
            continue
        lines_out = []
        for line in b.get("lines", []):
            horizontal = abs(line.get("dir", (1, 0))[1]) < 0.1
            out, prev, size_max = [], None, 0.0
            for span in line.get("spans", []):
                size = span.get("size") or 10
                for ch in span.get("chars", []):
                    c = ch["c"]
                    if (horizontal and prev is not None and c != " " and prev[0] != " "
                            and ch["bbox"][0] - prev[1] > gap_ratio * size):
                        out.append(" ")
                    out.append(c)
                    prev = (c, ch["bbox"][2])
                    size_max = max(size_max, size)
            s = "".join(out).strip()
            if s:
                x0, y0, x1, y1 = line["bbox"]
                lines_out.append((x0, y0, x1, y1, s, size_max))
        if lines_out:
            out_blocks.append(lines_out)
    return out_blocks


def page_text(page: pymupdf.Page, gap_ratio: float = 0.25) -> str:
    """텍스트 레이어 + 띄어쓰기 복원 (블록은 줄바꿈으로 이음)."""
    return "\n".join("\n".join(ln[4] for ln in b) for b in page_lines(page, gap_ratio)).strip()


def norm_box(page: pymupdf.Page, r) -> list[int]:
    """쪽 좌표 → 0~1000 비율 좌표 (OCR 블록과 같은 기준)."""
    R = page.rect
    return [round((r[0] - R.x0) / R.width * 1000), round((r[1] - R.y0) / R.height * 1000),
            round((r[2] - R.x0) / R.width * 1000), round((r[3] - R.y0) / R.height * 1000)]


def _table_markdown(table, lines: list[tuple]) -> str | None:
    """선으로 그린 표 → 마크다운 표. 칸 글자는 띄어쓰기를 복원한 줄 중 중심이 그 칸에 든 것."""
    rows = []
    for row in table.rows:
        cells = []
        for c in row.cells:
            if c is None:                                      # 병합된 칸
                cells.append("")
                continue
            txt = " ".join(ln[4] for ln in lines
                           if c[0] <= (ln[0] + ln[2]) / 2 <= c[2] and c[1] <= (ln[1] + ln[3]) / 2 <= c[3])
            cells.append(txt.replace("|", "\\|"))
        rows.append(cells)
    if not rows:
        return None
    n = max(len(r) for r in rows)
    rows = [(r + [""] * n)[:n] for r in rows]
    keep = [j for j in range(n) if any(r[j] for r in rows)]   # 표 인식이 만든 빈 열(간격용) 제거
    cols = [[r[j] for r in rows] for j in keep]
    merged: list[list[str]] = []                              # 병합 칸 때문에 어긋난 열: 어느 행에서도 둘 다 차지 않으면 한 열로
    for col in cols:
        if merged and all(not (a and b) for a, b in zip(merged[-1], col)):
            merged[-1] = [a or b for a, b in zip(merged[-1], col)]
        else:
            merged.append(col)
    rows = [list(r) for r in zip(*merged) if any(r)] if merged else []
    n = len(merged)
    if len(rows) < 2 or n < 2:
        return None
    # 칸 나누기가 어긋나 글자를 잃으면(병합 칸·여러 줄 칸 등) 표로 바꾸지 않는다 — 원문 보존이 우선
    inside = [ln for ln in lines if table.bbox[0] <= (ln[0] + ln[2]) / 2 <= table.bbox[2]
              and table.bbox[1] <= (ln[1] + ln[3]) / 2 <= table.bbox[3]]
    want = sum(len(re.sub(r"\s", "", ln[4])) for ln in inside)
    got = sum(len(re.sub(r"\s", "", c)) for r in rows for c in r)
    if want and got < 0.8 * want:
        return None
    md = ["| " + " | ".join(rows[0]) + " |", "|" + "|".join(["---"] * n) + "|"]
    return "\n".join(md + ["| " + " | ".join(r) + " |" for r in rows[1:]])


def _run_table_worker(argv: list[str], pdf_bytes: bytes, timeout_s: float) -> list:
    """표 탐색 자식 프로세스 실행 → [{bbox, rows}]. 죽으면(세그폴트 포함) []."""
    try:
        p = subprocess.run(argv, input=pdf_bytes, capture_output=True, timeout=timeout_s)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("table worker failed: %s", e)
        return []
    if p.returncode != 0:
        log.warning("table worker died rc=%s: 표 탐색 건너뜀", p.returncode)
        return []
    try:
        found = json.loads(p.stdout.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return []
    return [SimpleNamespace(bbox=t["bbox"],
                            rows=[SimpleNamespace(cells=r) for r in t["rows"]]) for t in found]


def _safe_find_tables(page: pymupdf.Page) -> list:
    """find_tables() 는 특정 PDF 에서 세그폴트를 낸다 (실측: LibreOffice 변환본).
    벡터 선이 있는 쪽만 별도 프로세스로 격리 실행하고, 실패하면 표 없이 진행한다."""
    try:
        drawings = page.get_drawings()
    except Exception:
        return []
    if not any(d.get("items") for d in drawings):
        return []                                               # 벡터 선 없음 → 선 표 없음
    try:
        pdf_bytes = page.parent.tobytes()
        pageno = page.number
    except Exception:
        return []
    worker = str(Path(__file__).with_name("_tables_child.py"))
    return _run_table_worker([sys.executable, worker, str(pageno)], pdf_bytes, _TABLE_WORKER_TIMEOUT)


def text_blocks(page: pymupdf.Page, regions: list[pymupdf.Rect] | None = None) -> list[dict] | None:
    """읽기 순서 블록 (제목·본문·표). 선으로 그린 표는 마크다운 표 블록 하나로 (화면이 표로 그림).
    regions 는 내용 빈 image 블록으로 세로 위치에 끼워 넣는다."""
    lines = [ln for b in page_lines(page) for ln in b]
    tables = _safe_find_tables(page)
    md_tables = []                                             # (bbox, 마크다운) — 표로 바꾼 칸의 줄은 본문에서 뺀다
    for t in tables:
        md = _table_markdown(t, lines)
        if md:
            md_tables.append((t.bbox, md))
    inside = lambda ln, bb: bb[0] <= (ln[0] + ln[2]) / 2 <= bb[2] and bb[1] <= (ln[1] + ln[3]) / 2 <= bb[3]
    rest = [ln for ln in lines if not any(inside(ln, bb) for bb, _ in md_tables)]
    blocks = blocks_from_lines(rest, page.rect.width, page.rect.height,
                               [t.bbox for t in tables if all(t.bbox != bb for bb, _ in md_tables)]) or []
    for bb, md in md_tables:
        box = norm_box(page, bb)
        at = next((i for i, b in enumerate(blocks) if b["bbox"] and b["bbox"][1] > box[1]), len(blocks))
        blocks.insert(at, {"type": "table", "text": md, "bbox": box})
    for r in regions or []:
        box = norm_box(page, r)
        at = next((i for i, b in enumerate(blocks) if b["bbox"] and b["bbox"][1] > box[1]), len(blocks))
        blocks.insert(at, {"type": "image", "text": "", "bbox": box, "region": True})
    return blocks or None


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
        return PagePlan("text", text=text, regions=picked, blocks=text_blocks(page, picked))

    if images or len(page.get_drawings()) >= 5:
        return PagePlan("ocr_page", reason="글자 없음 + 이미지·도형")    # 스캔본·인포그래픽
    return PagePlan("blank", text=text, reason="빈 쪽")


def render_region(page: pymupdf.Page, r: pymupdf.Rect, max_side: int, dpi: int = 200) -> bytes:
    """이미지 영역만 잘라 PNG 로 (긴 변이 max_side 를 넘지 않게)."""
    zoom = min(dpi / 72, max_side / max(r.width, r.height))
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=r).tobytes("png")


def box_rect(page: pymupdf.Page, box, pad: float = 0.0) -> tuple[pymupdf.Rect, list[float]]:
    """0~1000 좌표(+ 쪽 크기 대비 pad 여백) → (쪽 Rect, 실제로 자른 범위 0~1000)."""
    f = [max(0.0, box[0] / 1000 - pad), max(0.0, box[1] / 1000 - pad),
         min(1.0, box[2] / 1000 + pad), min(1.0, box[3] / 1000 + pad)]
    R = page.rect
    rect = pymupdf.Rect(R.x0 + R.width * f[0], R.y0 + R.height * f[1], R.x0 + R.width * f[2], R.y0 + R.height * f[3])
    return rect, [v * 1000 for v in f]
