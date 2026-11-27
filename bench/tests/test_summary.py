"""요약 LLM 단위 테스트: 한국어 요약 + 핵심 키워드."""
import pytest

from model_bench.tasks import run_summary

pytestmark = pytest.mark.model


def test_summary(llm_spec, summary_input, cfg, record, require):
    require(llm_spec)
    rec = run_summary(llm_spec, summary_input, cfg=cfg, record=record)
    assert rec["ok"], rec["error"]
    m = rec["metrics"]
    print(f"\n[{llm_spec.name}] {m}\n{rec['resources']}\n--- 출력 ---\n{rec['output']}")

    assert rec["output"].strip(), "빈 출력"
    assert m["korean_ratio"] >= cfg["summary"].get("min_korean_ratio", 0.6), "한국어로 답하지 않음"
    assert m["output_chars"] < m["input_chars"], "요약이 원문보다 김"
