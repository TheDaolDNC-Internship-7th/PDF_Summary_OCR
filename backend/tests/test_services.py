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
    assert d["conclusion"] == ""                                      # 모델이 결론을 채워도 버린다
    try:
        _clean({"overview": "", "key_points": []})
        raise AssertionError("빈 요약은 실패해야 함")
    except ValueError:
        pass


def test_split_chunks_keeps_page_ranges():
    pages = [{"page_no": i, "text": "가" * 100} for i in range(1, 6)]
    chunks = split_chunks(pages, 250)
    assert [w for w, _ in chunks] == ["p.1~2", "p.3~4", "p.5"]
    assert split_chunks([{"page_no": 1, "text": "나" * 500}], 200)[0] == ("p.1", "[p.1]\n" + "나" * 194)


def test_split_chunks_never_exceed_size_with_labels():
    short = [{"page_no": i, "text": "가" * 20} for i in range(1, 51)]
    long = [{"page_no": 51, "text": "나" * 1000}]
    chunks = split_chunks(short + long, 300)
    assert all(len(text) <= 300 for _, text in chunks)
    joined = "".join(text for _, text in chunks)
    assert joined.count("가") == 20 * 50 and joined.count("나") == 1000           # 글자를 잃지 않는다


def test_chunk_pages_splits_long_paragraphs():
    out = chunk_pages([{"page_no": 1, "text": "a" * 50 + "\n" + "b" * 50}, {"page_no": 2, "text": "c" * 130}], 60)
    assert [c["page_no"] for c in out] == [1, 1, 2, 2, 2] and max(len(c["text"]) for c in out) <= 60


def test_export_omits_empty_conclusion_and_preserves_saved_conclusion():
    from app.services.export import summary_lines

    doc = {"file_name": "sample.pdf", "page_count": 1, "ocr_used": False,
           "created_at": "2026-11-30"}
    summary = {"overview": "핵심 메시지", "key_points": [{"title": "조건", "description": "측정 후 확정"}],
               "conclusion": ""}
    lines = summary_lines(doc, summary, [], "local")
    assert ("h", "결론") not in lines
    assert ("h", "한눈에 보기") in lines and ("h", "주요 내용") in lines
    summary["conclusion"] = "기존 저장된 결론"
    assert ("p", "기존 저장된 결론") in summary_lines(doc, summary, [], "local")


def test_chunk_pages_retain_exact_source_page_markers():
    chunks = split_chunks([{"page_no": 3, "text": "기존 SQLite 사용"},
                           {"page_no": 4, "text": "PostgreSQL 전환 미구현"}], 100)
    assert chunks == [("p.3~4", "[p.3]\n기존 SQLite 사용\n[p.4]\nPostgreSQL 전환 미구현")]


def test_extraction_reports_current_page_before_ocr():
    import io
    from PIL import Image
    from app.services.extract import extract

    frames = [Image.new('RGB', (20, 20), color) for color in ('white', 'black')]
    data = io.BytesIO()
    frames[0].save(data, format='TIFF', save_all=True, append_images=frames[1:])
    events = []

    class AI:
        def ocr(self, png):
            assert events[-1]['page'] == len(calls) + 1
            calls.append(png)
            return '인식한 텍스트', 'test'

    calls = []
    result = extract(data.getvalue(), 'image', AI(), {}, lambda **s: events.append(s))
    assert len(result.pages) == 2
    assert events == [{'phase': 'ocr', 'page': 1, 'total': 2},
                      {'phase': 'ocr', 'page': 2, 'total': 2}]


def test_summary_reports_page_range_and_final_stage():
    from app.services.summarize import summarize

    events = []

    class AI:
        def chat(self, *args, **kwargs):
            if 'schema' not in kwargs:
                assert events[-1]['phase'] == 'chunk_summary'
                return '부분 메모', 'test'
            assert events[-1] == {'phase': 'final_summary', 'total': 2}
            return '{"overview":"개요","key_points":[{"title":"제목","description":"설명"}],"keywords":[]}', 'test'

    summarize([{'page_no': 1, 'text': '가' * 30}, {'page_no': 2, 'text': '나' * 30}],
              'local', AI(), {'summary': {'chunk_chars': 50}}, lambda **s: events.append(s))
    assert [s.get('pages') for s in events[:-1]] == ['p.1', 'p.2']


def test_progress_is_isolated_by_request(monkeypatch):
    from app.services import progress

    monkeypatch.setattr(progress, "_jobs", {})

    progress.reporter('request-a')(phase='ocr', page=2, total=3)
    progress.reporter('request-b')(phase='final_summary', total=5)
    assert progress.get('request-a') == {'phase': 'ocr', 'page': 2, 'total': 3}
    assert progress.get('request-b')['phase'] == 'final_summary'
    assert progress.get('unknown') == {}


def test_long_summary_retries_truncated_json_with_more_tokens():
    from app.services.ai import FakeAI
    from app.services.summarize import summarize

    class TruncatedAI(FakeAI):
        def __init__(self):
            self.limits = []

        def chat(self, llm, system, prompt, schema=None, options=None):
            self.limits.append((bool(schema), options['max_tokens']))
            if schema and options['max_tokens'] < 4096:
                return '{"overview": "잘린 응답', 'test'
            return super().chat(llm, system, prompt, schema, options=options)

    ai = TruncatedAI()
    summary, keywords, _, _ = summarize(
        [{'page_no': i, 'text': '교육 사업은 승인 후 진행 예정이다. ' * 300} for i in range(1, 4)],
        'local', ai, {'summary': {'chunk_chars': 6000, 'chunk_max_tokens': 512}})
    assert summary['overview'] and summary['key_points'] and keywords
    assert ai.limits[-2:] == [(True, 2048), (True, 4096)]
    assert all(limit == 512 for schema, limit in ai.limits if not schema)


def test_summary_respects_configured_final_token_limit():
    from app.services.ai import FakeAI
    from app.services.summarize import summarize

    class AI(FakeAI):
        def chat(self, *args, **kwargs):
            assert kwargs['options'] == {'max_tokens': 3000}
            return super().chat(*args, **kwargs)

    summarize(PAGES, 'local', AI(), {'summary': {'final_max_tokens': 3000}})


def test_long_summary_chunks_only_within_max_chars():
    from app.services.ai import FakeAI
    from app.services.summarize import summarize

    class AI(FakeAI):
        def __init__(self):
            self.chunk_chars = 0

        def chat(self, llm, system, prompt, schema=None, options=None):
            if not schema:
                self.chunk_chars += prompt.count('가')
            return super().chat(llm, system, prompt, schema, options=options)

    ai = AI()
    pages = [{'page_no': i, 'text': '가' * 2000} for i in range(1, 51)]   # 10만 자
    summarize(pages, 'local', ai, {'summary': {'max_chars': 10000, 'chunk_chars': 3000}})
    assert ai.chunk_chars == 10000


def test_summary_retry_falls_back_when_larger_limit_rejected():
    from app.errors import AIFailed
    from app.services.ai import FakeAI
    from app.services.summarize import summarize

    class AI(FakeAI):
        def __init__(self):
            self.limits = []

        def chat(self, llm, system, prompt, schema=None, options=None):
            self.limits.append(options['max_tokens'])
            if len(self.limits) == 1:
                return '{"overview": "잘린 응답', 'test'
            if options['max_tokens'] > 2048:
                raise AIFailed('max_tokens too large')
            return super().chat(llm, system, prompt, schema, options=options)

    ai = AI()
    summary, _, _, _ = summarize(PAGES, 'local', ai, {'summary': {}})
    assert summary['overview'] and ai.limits == [2048, 4096, 2048]


def test_progress_endpoint_validates_job_id():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers.documents import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    assert c.get("/api/documents/progress/abc-123_X").status_code == 200
    assert c.get("/api/documents/progress/bad.id").status_code == 422
    assert c.get("/api/documents/progress/" + "a" * 65).status_code == 422
