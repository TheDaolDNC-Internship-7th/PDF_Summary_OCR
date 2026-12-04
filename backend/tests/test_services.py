"""서비스 함수 단위 테스트."""
import pytest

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


# ------------------------------------------------------------- 구간별 요약: 구간 나누기
def _p(no, text):
    return {"page_no": no, "text": text}


def test_split_sections_by_title_blocks():
    from app.services.summarize import split_sections
    body = "[본문] " + "가" * 900
    pages = [_p(1, f"[제목] 1. 추진 배경\n\n{body}"), _p(2, body),
             _p(3, f"{body}\n\n[제목] 2. 추진 계획\n\n{body}"), _p(4, body),
             _p(5, f"[제목] 3. 기대 효과\n\n{body}")]
    secs = split_sections(pages, min_chars=1500, max_sections=8)
    assert [s["heading"] for s in secs] == ["1. 추진 배경", "2. 추진 계획", "3. 기대 효과"]
    assert [(s["page_from"], s["page_to"]) for s in secs] == [(1, 3), (3, 4), (5, 5)]   # 3쪽 앞부분은 1구간에 이어짐
    assert "[p.3]" in secs[0]["text"] and "2. 추진 계획" not in secs[0]["text"]


def test_split_sections_merges_small_and_caps_count():
    from app.services.summarize import split_sections
    pages = [_p(i, f"[제목] 슬라이드 {i}\n[본문] " + "나" * 400) for i in range(1, 21)]   # 쪽마다 제목 (발표 자료)
    secs = split_sections(pages, min_chars=1500, max_sections=4)
    assert 2 <= len(secs) <= 4 and secs[0]["page_from"] == 1 and secs[-1]["page_to"] == 20
    assert all(b["page_from"] == a["page_to"] + 1 for a, b in zip(secs, secs[1:]))      # 빠짐·겹침 없음


def test_split_sections_without_structure_falls_back_to_pages():
    from app.services.summarize import split_sections
    pages = [_p(i, "다" * 1000) for i in range(1, 7)]              # 제목 표시 없음 (예전 문서·레이아웃 없는 OCR)
    secs = split_sections(pages, min_chars=1500, max_sections=8)
    assert len(secs) >= 2 and all(s["heading"] is None for s in secs)
    numbered = [_p(1, "제1장 총칙\n" + "라" * 2000), _p(2, "제2장 운영\n" + "라" * 2000)]
    assert [s["heading"] for s in split_sections(numbered, 1500, 8)] == ["제1장 총칙", "제2장 운영"]


def test_split_sections_short_document_is_not_split():
    from app.services.summarize import split_sections
    assert split_sections([_p(1, "[제목] A\n[본문] 짧은 글"), _p(2, "[제목] B\n[본문] 짧은 글")], 1500, 8) == []


def test_chunked_summary_respects_max_chars():
    from app.services.ai import FakeAI
    from app.services.summarize import summarize

    class RecordingAI(FakeAI):
        def __init__(self):
            self.prompts = []

        def chat(self, llm, system, prompt, schema=None, on_text=None):
            self.prompts.append(prompt)
            return super().chat(llm, system, prompt, schema, on_text)

    ai = RecordingAI()
    summarize([_p(1, "가" * 100 + "LIMIT_EXCEEDED"), _p(2, "EXCLUDED_PAGE")],
              "local", ai, {"summary": {"max_chars": 100, "chunk_chars": 40}})
    assert len(ai.prompts) == 4  # 조각 3개 + 최종 요약
    assert all("LIMIT_EXCEEDED" not in p and "EXCLUDED_PAGE" not in p for p in ai.prompts)


@pytest.mark.parametrize("vectors", [[], [[0.0] * 1024], [[0.0] * 1024, [0.0]]])
def test_index_rejects_incomplete_or_invalid_embeddings(monkeypatch, vectors):
    from app.errors import AIFailed
    from app.services import search
    from app.services.ai import FakeAI

    class BrokenAI(FakeAI):
        def embed(self, texts):
            return vectors, self.embed_model()

    saved = []
    monkeypatch.setattr(search.db, "get_pages", lambda _: [_p(1, "abcd")])
    monkeypatch.setattr(search.db, "save_chunks", lambda *args: saved.append(args))
    with pytest.raises(AIFailed):
        search.index_document(1, BrokenAI(), {"search": {"chunk_chars": 2}})
    assert saved == []
