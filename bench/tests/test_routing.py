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
    page.insert_textbox(pymupdf.Rect(20, 50, 380, 100), "left right")
    page.insert_textbox(pymupdf.Rect(20, 200, 380, 240), "below")
    from model_bench.routing import fast_blocks
    out = fast_blocks(page)
    texts = [(b["type"], b["text"]) for b in out]
    assert texts[0] == ("text", "left right")      # 같은 줄은 그대로, 위→아래 순서
    assert texts[1] == ("text", "below")
    assert all(b["bbox"] and 0 <= min(b["bbox"]) <= max(b["bbox"]) <= 1000 for b in out)


def test_blocks_close_lines_on_same_row_merge():
    # 같은 줄이 폰트 때문에 둘로 쪼개졌으면(간격 작음) 합친다
    from model_bench.routing import blocks_from_lines
    lines = [(50, 100, 120, 112, "앞부분", 11), (124, 100, 200, 112, "뒷부분", 11)]
    out = blocks_from_lines(lines, 595, 842, [])
    assert out is not None and len(out) == 1
    assert out[0]["text"] == "앞부분 뒷부분"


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


def _two_col_lines():
    left = [(50, y, 270, y + 12, f"왼쪽{i}", 11) for i, y in enumerate(range(100, 300, 20))]
    right = [(320, y, 540, y + 12, f"오른쪽{i}", 11) for i, y in enumerate(range(100, 300, 20))]
    return left + right


def test_blocks_two_columns_do_not_merge_across():
    from model_bench.routing import blocks_from_lines
    out = blocks_from_lines(_two_col_lines(), 595, 842, [])
    assert out is not None and len(out) >= 2
    for b in out:   # 어떤 블록도 양쪽 컬럼을 가로지르지 않는다
        assert b["bbox"][2] - b["bbox"][0] <= 500, b
    left = [b for b in out if "왼쪽" in b["text"]]
    right = [b for b in out if "오른쪽" in b["text"]]
    assert left and right
    assert all("오른쪽" not in b["text"] for b in left)
    assert all("왼쪽" not in b["text"] for b in right)
    assert max(b["bbox"][2] for b in left) < min(b["bbox"][0] for b in right)


def test_blocks_single_column_still_merges():
    from model_bench.routing import blocks_from_lines
    lines = [(50, y, 400, y + 12, f"본문{i}", 11) for i, y in enumerate(range(100, 200, 20))]
    out = blocks_from_lines(lines, 595, 842, [])
    assert out is not None and len(out) == 1
    assert out[0]["type"] == "text"


def _card_lines(x0, tag, name, desc, y):
    return [
        (x0, y, x0 + 200, y + 10, tag, 9),
        (x0, y + 16, x0 + 200, y + 30, name, 14),
        (x0, y + 36, x0 + 200, y + 46, desc, 10),
    ]


def test_blocks_card_label_title_desc_merge_into_one():
    # 카드(라벨+제목+설명)는 한 블록 — 제목이 앞뒤를 가르지 않는다
    from model_bench.routing import blocks_from_lines
    lines = (_card_lines(50, "OCR", "Unlimited-OCR-2", "스캔 쪽 글자", 100)
             + _card_lines(320, "그림 읽기", "Surya 2.5", "그래프·표", 100))
    out = blocks_from_lines(lines, 595, 842, [])
    assert out is not None and len(out) == 2
    assert out[0]["text"] == "OCR Unlimited-OCR-2 스캔 쪽 글자"
    assert out[1]["text"] == "그림 읽기 Surya 2.5 그래프·표"


def test_blocks_consecutive_numbered_heads_stay_split():
    # 번호 머리말 연속은 각자 분리 유지 (라벨 흡수 규칙이 제목+제목을 합치지 않는다)
    from model_bench.routing import blocks_from_lines
    lines = [(50, y, 400, y + 12, t, 11)
             for y, t in ((100, "1. 추진 배경"), (120, "2. 기술 스택"), (140, "3. 일정"))]
    out = blocks_from_lines(lines, 595, 842, [])
    assert out is not None and len(out) == 3
    assert all(b["type"] == "title" for b in out)


def test_blocks_title_keeps_following_body():
    # 본문 문서: 제목 뒤 본문은 제목 블록에 합류한다
    from model_bench.routing import blocks_from_lines
    lines = [(50, 100, 400, 116, "1. 서론", 15),
             (50, 124, 400, 136, "첫 문단이다.", 11),
             (50, 152, 400, 164, "둘째 문단이다.", 11)]
    out = blocks_from_lines(lines, 595, 842, [])
    assert out is not None and len(out) == 2
    assert out[0] == {"type": "title", "text": "1. 서론 첫 문단이다.",
                      "bbox": out[0]["bbox"]}
    assert out[1]["text"] == "둘째 문단이다."


def test_fast_blocks_marks_tables():
    import pymupdf
    from model_bench.config import BENCH_DIR
    from model_bench.routing import fast_blocks
    doc = pymupdf.open(BENCH_DIR / "samples_real" / "arch_10p.pdf")
    out = fast_blocks(doc[0])
    assert any(b["type"] == "table" for b in out)
    assert out[0]["text"].startswith("PDF Brief AI")
