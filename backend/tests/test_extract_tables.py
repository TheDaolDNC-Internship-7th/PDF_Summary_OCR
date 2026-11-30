"""실제 PDF 도형/텍스트로 본문·표 교체와 실패 시 보존을 검증한다."""
from types import SimpleNamespace

import pymupdf
import pytest

from app.services.extract import extract, extract_digital_page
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
            tables = page.find_tables(strategy="lines_strict").tables
            def convert():
                raise RuntimeError("conversion failed")
            monkeypatch.setattr(tables[0], "to_markdown", convert if failure == "conversion" else lambda: "|lost|")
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
        doc.new_page()
        ai = SimpleNamespace(ocr=lambda png: ("<PAGE>OCR text</PAGE>", "test"))
        result = extract(doc.tobytes(), "pdf", ai, {})
    assert result.pages == [{"page_no": 1, "text": "OCR text", "source": "ocr"}]


def test_markdown_and_cell_breaks_reach_summary_prompt(monkeypatch):
    doc, page = make_page()
    with doc:
        tables = page.find_tables(strategy="lines_strict").tables
        markdown = tables[0].to_markdown().replace("wrapped0", "<br>wrapped0")
        monkeypatch.setattr(tables[0], "to_markdown", lambda: markdown)
        monkeypatch.setattr(pymupdf.Page, "find_tables", lambda *a, **kw: SimpleNamespace(tables=tables))
        text = extract_digital_page(page, page.get_text().strip())
    prompts = []
    def chat(llm, system, prompt, **kwargs):
        prompts.append(prompt)
        return ('{"overview":"test","key_points":[{"title":"t","description":"d"}],'
                '"conclusion":"c","keywords":[]}', "test")
    summarize([{"page_no": 1, "text": text}], "local", SimpleNamespace(chat=chat), {})
    assert markdown.strip() in text
    assert text in prompts[0]
    assert "<br>wrapped0" in prompts[0]
