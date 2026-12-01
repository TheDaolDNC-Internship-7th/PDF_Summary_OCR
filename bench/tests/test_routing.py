"""라우터 단위 테스트 (모델 불필요)."""
from model_bench.routing import FAST_MIN_CHARS, classify_page, text_chars


def test_text_chars_ignores_whitespace():
    assert text_chars("가 나\n다 라") == 4
    assert text_chars("") == 0


def test_classify_page_threshold():
    assert classify_page(chars=FAST_MIN_CHARS) == "fast"
    assert classify_page(chars=FAST_MIN_CHARS - 1) == "vlm"
    assert classify_page(chars=0) == "vlm"


def test_classify_page_tables_stay_fast():
    # 디지털 표는 텍스트 레이어가 정확하므로 fast (VLM 오기입 방지)
    assert classify_page(chars=500, img_coverage=0.1) == "fast"


def test_classify_page_image_heavy_goes_vlm():
    assert classify_page(chars=500, img_coverage=0.3) == "vlm"


def test_fast_blocks_orders_lines():
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=400)
    page.insert_textbox(pymupdf.Rect(200, 50, 380, 100), "right")
    page.insert_textbox(pymupdf.Rect(20, 50, 180, 100), "left")
    page.insert_textbox(pymupdf.Rect(20, 200, 380, 240), "below")
    from model_bench.routing import fast_blocks
    out = fast_blocks(page)
    texts = [(b["type"], b["text"]) for b in out]
    assert texts[0] == ("text", "left right")      # 같은 줄은 x 순서로 합침
    assert texts[1] == ("text", "below")
    assert all(b["bbox"] and 0 <= min(b["bbox"]) <= max(b["bbox"]) <= 1000 for b in out)


def test_fast_blocks_detects_titles_by_size():
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=400)
    page.insert_textbox(pymupdf.Rect(20, 20, 380, 60), "Big Title", fontsize=20)
    page.insert_textbox(pymupdf.Rect(20, 80, 380, 200), "body one. body two. body three.", fontsize=11)
    from model_bench.routing import fast_blocks
    out = fast_blocks(page)
    assert [(b["type"], b["text"]) for b in out] == [
        ("title", "Big Title"), ("text", "body one. body two. body three.")]


def test_fast_blocks_marks_tables():
    import pymupdf
    from model_bench.config import BENCH_DIR
    from model_bench.routing import fast_blocks
    doc = pymupdf.open(BENCH_DIR / "samples_real" / "arch_10p.pdf")
    out = fast_blocks(doc[0])
    assert any(b["type"] == "table" for b in out)
    assert out[0]["text"].startswith("PDF Brief AI")
