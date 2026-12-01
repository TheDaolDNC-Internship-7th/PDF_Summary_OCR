"""서비스 함수 단위 테스트."""
from app.services.extract import clean_ocr_text
from app.services.search import chunk_pages
from app.services.summarize import _clean, _parse, find_pages, split_chunks

PAGES = [{"page_no": 1, "text": "평생교육법 개정 내용"}, {"page_no": 2, "text": "진로 교육과 평생 교육법"},
         {"page_no": 3, "text": "기타"}]


def test_clean_ocr_text_unlimited_and_deepseek_formats():
    raw = ("<PAGE><BLOCK>title[266, 75, 702, 105]<FORK>2026년 계획\n"
           "<BLOCK>text[83, 173, 874, 237]<FORK>본문입니다.\n\n\n\n"
           "<|ref|>text<|/ref|><|det|>[[1, 2, 3, 4]]<|/det|>둘째 블록")
    assert clean_ocr_text(raw) == "2026년 계획\n본문입니다.\n\n둘째 블록"


def test_find_pages_sees_through_table_cell_breaks():
    pages = [{"page_no": 1, "text": "|제목|\n|---|\n|평생<br>교육법|"}, {"page_no": 2, "text": "다른 내용"}]
    assert find_pages("평생교육법", pages) == [1]


def test_find_pages_ignores_space_and_case():
    assert find_pages("평생교육법", PAGES) == [1, 2]
    assert find_pages("없음", PAGES) == []


def test_parse_handles_code_fence_and_think():
    assert _parse('<think>음</think>```json\n{"a": 1}\n```') == {"a": 1}
    assert _parse('앞말 {"a": 2} 뒷말') == {"a": 2}


def test_clean_dedupes_keywords_and_requires_fields():
    d = _clean({"overview": " 개요 ", "key_points": [{"title": "t", "description": "d"}], "conclusion": "c",
                "keywords": [{"word": "AI", "category": "기술"}, {"word": "ai", "category": "x"}, {"word": ""}]})
    assert d["overview"] == "개요" and [k["word"] for k in d["keywords"]] == ["AI"]
    try:
        _clean({"overview": "", "key_points": []})
        raise AssertionError("빈 요약은 실패해야 함")
    except ValueError:
        pass


def test_split_chunks_keeps_page_ranges():
    pages = [{"page_no": i, "text": "가" * 100} for i in range(1, 6)]
    chunks = split_chunks(pages, 250)
    assert [w for w, _ in chunks] == ["p.1~2", "p.3~4", "p.5"]
    assert split_chunks([{"page_no": 1, "text": "나" * 500}], 200)[0] == ("p.1", "나" * 200)


def test_chunk_pages_splits_long_paragraphs():
    out = chunk_pages([{"page_no": 1, "text": "a" * 50 + "\n" + "b" * 50}, {"page_no": 2, "text": "c" * 130}], 60)
    assert [c["page_no"] for c in out] == [1, 1, 2, 2, 2] and max(len(c["text"]) for c in out) <= 60



def test_summary_strips_block_markers():
    from app.services.summarize import _clean
    out = _clean({"overview": "[제목] 2026년 계획 [본문] 현재 문서는", "key_points": [{"title": "[표] 일정", "description": "1단계"}],
                  "conclusion": "", "keywords": []})
    assert out["overview"] == "2026년 계획 현재 문서는" and out["key_points"][0]["title"] == "일정"
