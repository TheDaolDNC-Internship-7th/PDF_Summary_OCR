"""pytest 설정.

모델 교체 예시
  uv run pytest tests/test_summary.py --llm-model "gemma-4-e2b:UD-Q4_K_XL"          # bench.yaml 의 name
  uv run pytest tests/test_summary.py --llm-model "hf://unsloth/Qwen3-1.7B-GGUF/Qwen3-1.7B-Q4_K_M.gguf"
  uv run pytest tests/test_ocr.py --ocr-model "ollama:qwen2.5vl:3b"                  # Ollama 도 가능
  uv run pytest -m "not model"            # 모델 서버 없이 순수 단위 테스트만
기본은 bench.yaml 의 후보 목록 전체. 서버/모델이 없으면 해당 케이스는 skip.
결과는 results/*.jsonl 에 기록 (--no-record 로 끔).
"""
from __future__ import annotations

import pytest

from model_bench.backends import Client, ModelSpec
from model_bench.config import load_config, pick_specs

OPTS = {  # fixture 이름: (태스크, CLI 옵션)
    "ocr_spec": ("ocr", "--ocr-model"),
    "embed_spec": ("embedding", "--embed-model"),
    "llm_spec": ("summary", "--llm-model"),
}


def pytest_addoption(parser):
    g = parser.getgroup("model-bench")
    for _, (task, opt) in OPTS.items():
        g.addoption(opt, action="append", default=None,
                    help=f"{task} 모델 (설정 name 또는 ollama:<id> / openai:<id>@<url>). 여러 번 지정 가능")
    g.addoption("--bench-config", default=None, help="설정 파일 경로")
    g.addoption("--no-record", action="store_true", help="results/ 에 결과를 기록하지 않음")


def _cfg(config) -> dict:
    if not hasattr(config, "_bench_cfg"):
        config._bench_cfg = load_config(config.getoption("--bench-config"))
    return config._bench_cfg


def pytest_generate_tests(metafunc):
    cfg = _cfg(metafunc.config)
    for fixture, (task, opt) in OPTS.items():
        if fixture in metafunc.fixturenames:
            specs = pick_specs(cfg, task, metafunc.config.getoption(opt))
            metafunc.parametrize(fixture, specs, ids=[s.name for s in specs])
    if "ocr_input" in metafunc.fixturenames:
        inputs = cfg["ocr"]["inputs"]
        metafunc.parametrize("ocr_input", inputs, ids=[i.split("/")[-1] for i in inputs])
    if "summary_input" in metafunc.fixturenames:
        inputs = cfg["summary"]["inputs"]
        metafunc.parametrize("summary_input", inputs, ids=[i.split("/")[-1] for i in inputs])


@pytest.fixture(scope="session")
def cfg(request) -> dict:
    return _cfg(request.config)


@pytest.fixture(scope="session")
def record(request) -> bool:
    return not request.config.getoption("--no-record")


_avail: dict[str, tuple[bool, str]] = {}


@pytest.fixture
def require():
    """모델이 준비되지 않았으면 skip (사유 표시)."""
    def _require(spec: ModelSpec):
        key = repr(spec)
        if key not in _avail:
            _avail[key] = Client(spec).available()
        ok, why = _avail[key]
        if not ok:
            pytest.skip(f"{spec.name}: {why}")
    return _require
