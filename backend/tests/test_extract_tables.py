"""실제 PDF 도형/텍스트로 본문·표 교체와 실패 시 보존을 검증한다."""
from types import SimpleNamespace
import io
from PIL import Image

import pymupdf
import pytest

from app.services.extract import _FIND_TABLES, extract, extract_digital_page
from app.services.summarize import summarize


def make_page():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 40), "Before tables: digital document text")
    for number, top in enumerate((100, 280)):
        for x in (40, 180, 320):
            page.draw_line((x, top), (x, top + 120))
        for y in (top, top + 60, top + 120):
            page.draw_line((40, y), (320, y))
        for row in range(2):
            for col in range(2):
                page.insert_text((50 + col * 140, top + 20 + row * 60), f"T{number}R{row}C{col}")
        page.insert_text((50, top + 35), f"wrapped{number}")
    page.insert_text((40, 250), "Between tables")
    page.insert_text((40, 450), "After tables")
    return doc, page


def test_multiple_tables_preserve_body_order_and_no_duplicates():
    doc, page = make_page()
    with doc:
        result = extract_digital_page(page, page.get_text().strip())
        expected = ["Before tables", "T0R0C0", "Between tables", "T1R0C0", "After tables"]
        assert [result.index(x) for x in expected] == sorted(result.index(x) for x in expected)
        for n in range(2):
            for r in range(2):
                for c in range(2):
                    assert result.count(f"T{n}R{r}C{c}") == 1
        assert result.count("wrapped0") == 1
        assert "|---|" in result


def test_no_tables_keeps_original_exactly():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), "Ordinary text without any tables")
        original = page.get_text().strip()
        assert extract_digital_page(page, original) == original


@pytest.mark.parametrize("failure", ["detection", "conversion", "missing"])
def test_failure_preserves_entire_page(monkeypatch, failure):
    doc, page = make_page()
    with doc:
        original = page.get_text().strip()
        if failure == "detection":
            def detect(*args, **kwargs):
                raise RuntimeError("detection failed")
        else:
            tables = page.find_tables(**_FIND_TABLES).tables
            def convert():
                raise RuntimeError("conversion failed")
            lost = [["lost"] + [None] * (tables[0].col_count - 1)]
            monkeypatch.setattr(tables[0], "extract", convert if failure == "conversion" else lambda: lost)
            def detect(*args, **kwargs):
                return SimpleNamespace(tables=tables)
        monkeypatch.setattr(pymupdf.Page, "find_tables", detect)
        assert extract_digital_page(page, original) == original


def test_digital_path_uses_markdown_without_ocr():
    doc, _ = make_page()
    class NoOCR:
        def ocr(self, png):
            pytest.fail("digital page must not call OCR")
    with doc:
        result = extract(doc.tobytes(), "pdf", NoOCR(), {})
    assert result.pages[0]["source"] == "text_layer"
    assert "|---|" in result.pages[0]["text"]


def test_scan_path_does_not_detect_tables(monkeypatch):
    def detect(*args, **kwargs):
        pytest.fail("scan page must not detect tables")
    monkeypatch.setattr(pymupdf.Page, "find_tables", detect)
    with pymupdf.open() as doc:
        page = doc.new_page()
        image = io.BytesIO()
        Image.new("RGB", (100, 100), "gray").save(image, format="PNG")
        page.insert_image(page.rect, stream=image.getvalue())
        ai = SimpleNamespace(ocr=lambda png: ("<PAGE>OCR text</PAGE>", "test"))
        result = extract(doc.tobytes(), "pdf", ai, {})
    assert result.pages[0]["source"] == "ocr"
    assert result.pages[0]["text"] == "OCR text"


def test_markdown_and_cell_breaks_reach_summary_prompt(monkeypatch):
    doc, page = make_page()
    with doc:
        tables = page.find_tables(**_FIND_TABLES).tables
        rows = [[(c or "").replace("wrapped0", "\nwrapped0") if c else c for c in row] for row in tables[0].extract()]
        monkeypatch.setattr(tables[0], "extract", lambda: rows)
        monkeypatch.setattr(pymupdf.Page, "find_tables", lambda *a, **kw: SimpleNamespace(tables=tables))
        text = extract_digital_page(page, page.get_text().strip())
    prompts = []
    def chat(llm, system, prompt, **kwargs):
        prompts.append(prompt)
        return ('{"overview":"test","key_points":[{"title":"t","description":"d"}],'
                '"conclusion":"c","keywords":[]}', "test")
    summarize([{"page_no": 1, "text": text}], "local", SimpleNamespace(chat=chat), {})
    assert "<br>wrapped0" in text
    assert text in prompts[0]
    assert "<br>wrapped0" in prompts[0]


def table_page(cells, body_above=None, body_below=None):
    """2x2 선 표 + 위아래 본문. cells 는 [[r0c0, r0c1], [r1c0, r1c1]] (None 이면 비움)."""
    doc = pymupdf.open()
    page = doc.new_page()
    if body_above:
        page.insert_text((40, 40), body_above)
    for x in (40, 200, 360):
        page.draw_line((x, 120), (x, 240))
    for y in (120, 180, 240):
        page.draw_line((40, y), (360, y))
    for r, row in enumerate(cells):
        for c, cell in enumerate(row):
            if cell:
                page.insert_text((50 + c * 160, 145 + r * 60), cell)
    if body_below:
        page.insert_text((40, 300), body_below)
    return doc, page


def md_rows(text):
    return [line for line in text.split("\n") if line.startswith("|")]


def test_pipe_in_cell_is_escaped_and_column_count_kept():
    doc, page = table_page([["Name", "Val"], ["a|b", "1"]], body_above="Body text above the table here")
    with doc:
        result = extract_digital_page(page, page.get_text().strip())
    assert "a\\|b" in result
    import re
    counts = {len(re.split(r"(?<!\\)\|", row)) for row in md_rows(result)}
    assert len(counts) == 1


def test_empty_header_cell_has_no_fake_column_name():
    doc, page = table_page([["Name", None], ["x", "y"]], body_above="Body text above the table here")
    with doc:
        result = extract_digital_page(page, page.get_text().strip())
    assert "|---|" in result
    assert "Col" not in result
    assert md_rows(result)[0] == "|Name||"


def test_body_keeps_single_newlines_and_block_order():
    doc, page = table_page([["A1", "B1"], ["A2", "B2"]],
                           body_above="Body line one\nBody line two", body_below="Tail line one\nTail line two")
    with doc:
        result = extract_digital_page(page, page.get_text().strip())
    assert "Body line one\nBody line two" in result
    assert "Tail line one\nTail line two" in result
    assert result.index("Body line two") < result.index("|A1|") < result.index("Tail line one")
    assert "\n\n|A1|" in result and "|A2|B2|\n\nTail" in result


def test_page_without_drawings_skips_table_detection(monkeypatch):
    def detect(*args, **kwargs):
        pytest.fail("page without drawings must not run find_tables")
    monkeypatch.setattr(pymupdf.Page, "find_tables", detect)
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), "Ordinary text without any drawings at all")
        original = page.get_text().strip()
        assert extract_digital_page(page, original) == original


def test_fill_only_drawings_still_run_table_detection(monkeypatch):
    """실제 검증 PDF 는 표를 선 없이 채운 사각형(셀 배경)으로만 그린다 → 사전 검사가 건너뛰면 안 된다."""
    calls = []
    def detect(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(tables=[])
    monkeypatch.setattr(pymupdf.Page, "find_tables", detect)
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), "Text next to a shaded cell background")
        page.draw_rect((40, 100, 200, 160), color=None, fill=(0.95, 0.95, 0.95))
        original = page.get_text().strip()
        assert extract_digital_page(page, original) == original
    assert calls == [_FIND_TABLES]


def test_empty_bordered_box_is_not_a_table():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), "Text above an empty decorative frame")
        page.draw_rect((40, 100, 300, 200))
        page.insert_text((40, 260), "Text below the frame")
        original = page.get_text().strip()
        assert extract_digital_page(page, original) == original


def test_merged_pipeline_keeps_tables_blocks_and_progress():
    doc, _ = make_page()
    progress = []
    with doc:
        result = extract(doc.tobytes(), "pdf", SimpleNamespace(), {}, on_progress=progress.append)
    page = result.pages[0]
    assert progress == [{"page": 1, "pages": 1, "step": "text"}]
    assert len([b for b in page["blocks"] if b["type"] == "table"]) == 2
    for number in range(2):
        assert f"<br>wrapped{number}" in page["text"]
        for row in range(2):
            for col in range(2):
                assert page["text"].count(f"T{number}R{row}C{col}") == 1


def test_merged_pipeline_preserves_empty_header_and_literal_pipe():
    doc, _ = table_page([["Name", None], ["a|b", "value"]], body_above="Body text above the table here")
    with doc:
        result = extract(doc.tobytes(), "pdf", SimpleNamespace(), {})
    tables = [b for b in result.pages[0]["blocks"] if b["type"] == "table"]
    assert tables[0]["text"].startswith("|Name||")
    assert "a\\|b" in tables[0]["text"]
