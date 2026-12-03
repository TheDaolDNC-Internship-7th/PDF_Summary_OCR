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


def is_title_line(text: str, size: float, body: float) -> bool:
    """제목 줄 판정 (블록 묶음 + 표 추론 공용)."""
    if body > 0 and size > body * TITLE_SIZE_RATIO:
        return True
    return bool(_NUMBERED_HEAD.match(text or ""))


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
    """위→아래, 같은 줄은 왼쪽→오른쪽. 1단 전용 — 다단은 _column_order 가 처리한다."""
    bands: list[list[tuple]] = []
    for ln in sorted(lines, key=lambda b: b[1]):
        if bands and abs(ln[1] - bands[-1][0][1]) <= 10:
            bands[-1].append(ln)
        else:
            bands.append([ln])
    return [b for band in bands for b in sorted(band, key=lambda b: b[0])]


def _column_order(lines: list[tuple], body: float) -> tuple[list[tuple], bool]:
    """컬럼별 위→아래, 컬럼은 왼쪽→오른쪽. 2번째 값은 다단 판정 결과.
    제목 크기 줄·너무 긴 줄은 컬럼 판별에서 뺀다 (가로로 긴 줄이 컬럼을 하나로 붙여 버림).
    1단이면 기존 _reading_order 와 같은 순서를 돌려준다 (회귀 없음)."""
    if not lines:
        return [], False
    widths = sorted(ln[2] - ln[0] for ln in lines)
    med_w = widths[len(widths) // 2]
    struct = [ln for ln in lines
              if not (body > 0 and ln[5] > body * TITLE_SIZE_RATIO) and (ln[2] - ln[0]) <= 2 * med_w]
    if not struct:
        return _reading_order(lines), False
    xtol = max(2.0, 0.5 * body) if body > 0 else 6.0
    parent = list(range(len(struct)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(len(struct)):
        for j in range(i + 1, len(struct)):
            a, b = struct[i], struct[j]
            if not (a[2] < b[0] - xtol or b[2] < a[0] - xtol):   # x 겹침(또는 근접)
                ra, rb = find(i), find(j)
                if ra != rb:
                    parent[rb] = ra
    clusters: dict[int, list[tuple]] = {}
    for i, ln in enumerate(struct):
        clusters.setdefault(find(i), []).append(ln)
    if len(clusters) < 2:
        return _reading_order(lines), False
    spans = sorted(((min(l[0] for l in ls), max(l[2] for l in ls)) for ls in clusters.values()),
                   key=lambda s: s[0])

    def col_of(ln: tuple) -> int:
        cx = (ln[0] + ln[2]) / 2
        for k, (sx0, sx1) in enumerate(spans):
            if sx0 <= cx <= sx1:
                return k
        return min(range(len(spans)), key=lambda k: min(abs(cx - spans[k][0]), abs(cx - spans[k][1])))

    by_col: list[list[tuple]] = [[] for _ in spans]
    for ln in lines:
        by_col[col_of(ln)].append(ln)
    for col in by_col:
        col.sort(key=lambda b: b[1])
    return [ln for col in by_col for ln in col], True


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
        return is_title_line(text, size, body)   # "1. 추진 배경" · "3.1 기술 스택"

    def _in_table(ln: tuple) -> bool:
        cx, cy = (ln[0] + ln[2]) / 2, (ln[1] + ln[3]) / 2
        return any(t[0] <= cx <= t[2] and t[1] <= cy <= t[3] for t in tables)

    # 카드 라벨처럼 제목 바로 위 한 줄짜리 짧은 줄은 제목과 한 블록으로 묶는다.
    # (번호 머리말처럼 제목+제목 연속은 각자 분리 유지 — 이전 줄이 제목이면 흡수 안 함)
    _KICKER_MAX = 30

    def _group(ordered: list[tuple], x_rule: bool, xtol: float) -> list[list[tuple]]:
        groups: list[list[tuple]] = []
        for ln in ordered:
            is_title = _is_title(ln[4], ln[5])
            prev = groups[-1][-1] if groups else None
            gap = ln[1] - prev[3] if prev else 0
            gap_ok = bool(groups) and gap <= 0.8 * max(prev[3] - prev[1], 1)
            if gap_ok and x_rule and prev is not None:
                # 같은 컬럼 안에서만 합친다: x가 떨어져 있거나 위로 거슬러 올라가면 분리
                x_ok = not (ln[2] < prev[0] - xtol or ln[0] > prev[2] + xtol)
                gap_ok = x_ok and ln[1] >= prev[1] - 2.0
            if not groups:
                groups.append([ln])
            elif (is_title and gap_ok and len(groups[-1]) == 1 and prev is not None
                    and not _is_title(prev[4], prev[5]) and len(prev[4]) <= _KICKER_MAX):
                groups[-1].append(ln)      # 라벨 + 제목: 카드 하나로
            elif is_title:
                groups.append([ln])        # 제목은 새 블록을 시작한다 (뒤따르는 본문은 합류)
            elif gap_ok:
                groups[-1].append(ln)
            else:
                groups.append([ln])
        return groups

    def _emit(g: list[tuple]) -> dict:
        x0 = min(l[0] for l in g)
        y0 = min(l[1] for l in g)
        x1 = max(l[2] for l in g)
        y1 = max(l[3] for l in g)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        in_table = any(t[0] <= cx <= t[2] and t[1] <= cy <= t[3] for t in tables)
        is_title = _is_title(g[0][4], g[0][5])
        return {"type": "table" if in_table else ("title" if is_title else "text"),
                "text": " ".join(l[4] for l in g), "bbox": norm((x0, y0, x1, y1))}

    # 표 안 줄은 옛 규칙(y만) 그대로 묶는다 — 셀 행 순서를 깨지 않기 위해.
    # 표 밖 줄만 컬럼 분리 + x 겹침 규칙으로 묶는다. 표 블록은 y 위치에 끼워 넣는다.
    tbl_lines = [ln for ln in lines if _in_table(ln)]
    rest = [ln for ln in lines if not _in_table(ln)]
    ordered, multi = _column_order(rest, body)
    xtol = max(2.0, 0.5 * body) if body > 0 else 6.0
    out = [_emit(g) for g in _group(ordered, multi, xtol)]   # 컬럼 우선 읽기 순서 유지
    for b in (_emit(g) for g in _group(_reading_order(tbl_lines), False, xtol)):
        at = next((i for i, o in enumerate(out) if o["bbox"] and o["bbox"][1] > b["bbox"][1]), len(out))
        out.insert(at, b)
    return out or None
