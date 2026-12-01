"""디지털 PDF 표의 셀·본문 보존 추출."""
import inspect
import logging
import re
from collections import Counter

import pymupdf

log = logging.getLogger("pdfbrief.extract")

# 선으로 그은 표만 찾는다. PyMuPDF 2.x 의 기본 레이아웃 분석(use_layout)은 끈다:
# 검증 PDF(10쪽, 표 16개)에서 탐지 결과가 셀까지 같고 3.4초 → 0.3초. 합성 PDF 에서는 가짜 빈 열을 만들거나
# 선이 분명한 표를 놓치기도 했다. 1.x 에는 이 인자가 없어서 있을 때만 넘긴다.
_FIND_TABLES = {"strategy": "lines_strict"}
if "use_layout" in inspect.signature(pymupdf.table.find_tables).parameters:
    _FIND_TABLES["use_layout"] = False


def _has_drawings(page: pymupdf.Page) -> bool:
    """도형이 하나라도 있는지. 표 테두리는 선이나 채운 사각형(셀 배경 사이 틈)으로 그려지므로
    도형이 없는 페이지는 find_tables 를 건너뛴다 (이 검사는 쪽당 약 0.3ms)."""
    return any(d.get("items") for d in page.get_cdrawings())


def _md_cell(value: str | None) -> str:
    """셀 하나를 Markdown 표 칸으로. 병합으로 빈 칸(None)은 빈 문자열, | 는 \\|, 줄바꿈은 <br>."""
    text = (value or "").strip()
    return text.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _table_markdown(table) -> str | None:
    """표를 Markdown 으로. 헤더가 비면 빈 칸으로 둔다 (to_markdown 의 'Col1' 같은 가짜 이름을 쓰지 않음).
    글자가 하나도 없는 표(장식용 테두리 등)는 None."""
    rows = table.extract()
    if table.header.external:
        header, body = list(table.header.names), rows
    else:
        header, body = rows[0], rows[1:]
    lines = [header, *body]
    if any(len(row) != table.col_count for row in lines):
        raise ValueError("열 개수가 맞지 않는 표")
    if not any((cell or "").strip() for row in lines for cell in row):
        return None
    out = ["|" + "|".join(_md_cell(c) for c in header) + "|",
           "|" + "|".join("---" for _ in header) + "|"]
    out += ["|" + "|".join(_md_cell(c) for c in row) + "|" for row in body]
    return "\n".join(out)


def extract_digital_page(page: pymupdf.Page, original: str) -> str:
    """표를 Markdown 으로 교체한다. 불완전한 변환은 페이지 단위로 원문 보존.

    본문은 get_text("text") 와 같은 블록 순서·줄바꿈(줄마다 \\n)을 그대로 지키고,
    표는 그 위쪽 본문 바로 뒤에 끼운다. 표 앞뒤만 빈 줄로 띄운다.
    """
    try:
        if not _has_drawings(page):
            return original
        found = page.find_tables(**_FIND_TABLES).tables
        regions, tables = [], []          # tables: (y0, x0, markdown)
        for table in found:
            if table.row_count < 1 or table.col_count < 1:
                raise ValueError("불완전한 표")
            markdown = _table_markdown(table)
            if markdown is None:
                continue
            rect = pymupdf.Rect(table.bbox)
            # 외부 헤더도 Markdown 에 포함되므로 본문에서 함께 제외한다.
            if table.header.external:
                rect |= pymupdf.Rect(table.header.bbox)
            if any(rect.intersects(other) for other in regions):
                raise ValueError("표 영역 겹침")
            regions.append(rect)
            tables.append((rect.y0, rect.x0, markdown))
        if not tables:
            return original

        # 본문 조각: 블록 순서대로, 블록 안의 줄은 \n 으로 잇는다. 표 글자를 만나면 조각을 끊어
        # 표가 그 사이에 들어갈 수 있게 한다.
        removed = [[] for _ in tables]
        body: list[tuple[float, str]] = []          # (y0, text)
        piece: list[str] = []
        piece_top: list[float] = []

        def end_piece():
            text = "\n".join(piece)
            if text.strip():
                body.append((min(piece_top), text))
            piece.clear()
            piece_top.clear()

        for block in page.get_text("rawdict")["blocks"]:
            for line in block.get("lines", []):
                chars: list[dict] = []

                def end_line():
                    text = "".join(c["c"] for c in chars).strip()
                    if text:
                        piece.append(text)
                        piece_top.append(min(c["bbox"][1] for c in chars))
                    chars.clear()

                for span in line["spans"]:
                    for char in span["chars"]:
                        box = pymupdf.Rect(char["bbox"])
                        center = (box.tl + box.br) / 2
                        owner = next((i for i, rect in enumerate(regions) if center in rect), None)
                        if owner is None:
                            chars.append(char)
                            continue
                        removed[owner].append(char["c"])
                        end_line()
                        end_piece()
                end_line()
            end_piece()

        # 표에서 제외한 글자가 Markdown 에도 있는지 표별로 확인한다.
        for (_, _, markdown), chars in zip(tables, removed):
            available = Counter(re.sub(r"\s", "", markdown))
            required = Counter(re.sub(r"\s", "", "".join(chars)))
            if required - available:
                raise ValueError("표 변환 중 글자 누락")

        # 표는 '위쪽이 표보다 위에 있는 마지막 본문 조각' 바로 뒤에 둔다. 본문 순서는 건드리지 않는다.
        slots: dict[int, list[tuple[float, float, str]]] = {}
        for t in tables:
            above = [i for i, (y0, _) in enumerate(body) if y0 < t[0]]
            slots.setdefault(above[-1] + 1 if above else 0, []).append(t)
        parts: list[tuple[str, str]] = []           # (kind, text)
        for i in range(len(body) + 1):
            parts += [("table", t[2]) for t in sorted(slots.get(i, []))]
            if i < len(body):
                parts.append(("text", body[i][1]))
        out = parts[0][1]
        for (prev, _), (kind, text) in zip(parts, parts[1:]):
            out += ("\n" if prev == kind == "text" else "\n\n") + text
        return out
    except Exception:
        log.warning("표 추출 실패: 기존 텍스트 보존 (page=%s)", page.number + 1, exc_info=True)
        return original


