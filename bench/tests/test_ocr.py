"""OCR 모델 단위 테스트: 모델 × 입력(디지털 PDF / 깨끗한 이미지 / 스캔본) 조합."""
import pytest

from model_bench.tasks import run_ocr

pytestmark = pytest.mark.model


def test_ocr_extracts_text(ocr_spec, ocr_input, cfg, record, require):
    require(ocr_spec)
    rec = run_ocr(ocr_spec, ocr_input, cfg=cfg, record=record)
    assert rec["ok"], rec["error"]
    m = rec["metrics"]
    print(f"\n[{ocr_spec.name}] {ocr_input}: {m}\n{rec['resources']}\n--- 출력 ---\n{rec['output'][:500]}")

    assert rec["output"].strip(), "빈 출력"
    if "cer_nospace" in m:
        assert m["cer_nospace"] <= cfg["ocr"].get("max_cer", 0.5), \
            f"CER {m['cer_nospace']} > 기준 {cfg['ocr'].get('max_cer')}"
