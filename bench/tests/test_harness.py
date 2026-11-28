"""모델 서버 없이 돌아가는 하네스 자체 테스트 (지표·문서 로딩·스펙 파싱)."""
import pytest

from model_bench import metrics as M
from model_bench.backends import ModelSpec
from model_bench.config import resolve
from model_bench.docs import ground_truth, load_pages
from model_bench.report import aggregate, to_frame


def test_cer_basic():
    assert M.cer("안녕하세요", "안녕하세요") == 0
    assert M.cer("안녕하세요", "안넝하세요") == pytest.approx(0.2)
    assert M.cer("가 나 다", "가나다", ignore_space=True) == 0


def test_normalize_strips_layout_markup():
    raw = "<|ref|>title<|/ref|>[[10, 20, 300, 40]]\n# **제목**\n| 항목 | 값 |\n|---|---|\n- 본문"
    assert M.normalize_ocr(raw) == "제목 항목 값 본문"
    uocr = "<PAGE><BLOCK>title[266, 75, 702, 105]<FORK>2026년 계획\n<BLOCK>text[83, 173, 874, 237]<FORK>본문입니다."
    assert M.normalize_ocr(uocr) == "2026년 계획 본문입니다."


def test_summary_metrics():
    assert M.korean_ratio("한국어 text") == pytest.approx(3 / 7)
    assert M.keyword_coverage("로컬 모델로 OCR 수행", ["로컬모델", "ocr", "요약"]) == pytest.approx(2 / 3)
    assert M.rouge_l_char("가나다라", "가나다라") == 1


def test_retrieval_metrics():
    sim = [[0.9, 0.1, 0.2], [0.5, 0.4, 0.3]]
    m = M.retrieval_metrics(sim, [{0}, {1}], k=2)
    assert m["recall@1"] == 0.5 and m["recall@2"] == 1 and m["mrr"] == pytest.approx(0.75)


@pytest.mark.parametrize("s,backend,model,url", [
    ("qwen3:1.7b", "ollama", "qwen3:1.7b", None),
    ("ollama:hf.co/unsloth/gemma-4-E2B-it-GGUF:UD-Q4_K_XL", "ollama", "hf.co/unsloth/gemma-4-E2B-it-GGUF:UD-Q4_K_XL", None),
    ("openai:Unlimited-OCR-2@http://127.0.0.1:8081/v1", "openai", "Unlimited-OCR-2", "http://127.0.0.1:8081/v1"),
])
def test_spec_parse(s, backend, model, url):
    sp = ModelSpec.parse(s)
    assert (sp.backend, sp.model, sp.base_url) == (backend, model, url)


@pytest.mark.parametrize("s,gguf,mmproj", [
    ("hf://a/b-GGUF/m.gguf", "hf://a/b-GGUF/m.gguf", None),
    ("llamacpp:hf://a/b/m.gguf + hf://a/b/mmproj.gguf", "hf://a/b/m.gguf", "hf://a/b/mmproj.gguf"),
    ("./models/x.gguf", "./models/x.gguf", None),
])
def test_spec_parse_llamacpp(s, gguf, mmproj):
    sp = ModelSpec.parse(s)
    assert (sp.backend, sp.gguf, sp.mmproj) == ("llamacpp", gguf, mmproj)


def test_parse_llamacpp_memory_breakdown():
    from model_bench.llamacpp import parse_memory
    log = ("common_memory_breakdown_print: | memory breakdown [MiB]  | total    free    self   model   context   compute |\n"
           "common_memory_breakdown_print: |   - CUDA0 (NVIDIA GeForce GTX 1060 3GB) | 3013 = 900 + (2050 =  1700 +  100 +  250) + 63 |\n"
           "common_memory_breakdown_print: |   - Host                |                  1884 =  1804 +       0 +      80                |")
    m = parse_memory(log)
    assert m["gpu"]["self"] == 2050 and m["gpu"]["model"] == 1700 and m["host"]["self"] == 1884


@pytest.mark.parametrize("name,pages", [("ko_report.pdf", 2), ("ko_report_p1.png", 1), ("ko_report_p1_scan.jpg", 1)])
def test_load_samples(name, pages):
    path = resolve(f"samples/{name}")
    if not path.exists():
        pytest.skip("`uv run bench samples` 먼저 실행")
    ps = load_pages(path)
    assert len(ps) == pages and ps[0].png[:4] == b"\x89PNG"
    gt, src = ground_truth(path, ps)
    assert gt and src == "sidecar"


def test_report_aggregate():
    rows = [{"task": "ocr", "model": "a", "ok": True, "host": {"label": "h"}, "metrics": {"cer": 0.1}},
            {"task": "ocr", "model": "a", "ok": False, "host": {"label": "h"}, "error": "x"}]
    agg = aggregate(to_frame(rows), "ocr")
    assert agg.iloc[0]["runs"] == 2 and agg.iloc[0]["fails"] == 1 and agg.iloc[0]["cer"] == 0.1


def test_prompt_tag_separates_models_in_dashboard():
    rows = [{"task": "ocr", "model": "m", "ok": True, "host": {"label": "h"}, "metrics": {"cer": 0.1}},
            {"task": "ocr", "model": "m", "ok": True, "host": {"label": "h"}, "metrics": {"cer": 0.0},
             "prompt": "Transcribe...", "prompt_tag": "글자만 그대로 (영문 지시)"}]
    agg = aggregate(to_frame(rows), "ocr")
    assert sorted(agg["model"]) == ["m", "m · 글자만 그대로 (영문 지시)"]
