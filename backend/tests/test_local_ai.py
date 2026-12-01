"""LocalAI 설정 해석·상태 보고 (모델 서버는 띄우지 않는다 — 없는 파일만 지정)."""
import pytest

from app import config
from app.errors import AIUnavailable
from app.services.ai import LocalAI

MISSING = "hf://nobody/none-GGUF/none.gguf"


def make(patch):
    return LocalAI(config.with_patch({"ai": {"mode": "local", **patch}}))


def test_status_reports_missing_models_without_starting_servers():
    ai = make({"ocr": [{"name": "o", "gguf": MISSING}], "llm": {"local": {"name": "l", "gguf": MISSING}},
               "embedding": {"name": "e", "gguf": MISSING}})
    st = ai.status()
    assert st["ocr"][0]["available"] is False and "미설치" in st["ocr"][0]["reason"]
    assert st["llm"]["local"]["available"] is False and st["embedding"]["available"] is False


def test_unavailable_models_raise_msg04():
    ai = make({"ocr": [{"name": "o", "gguf": MISSING}], "llm": {"local": {"name": "l", "gguf": MISSING}}})
    with pytest.raises(AIUnavailable) as e:
        ai.ocr(b"png")
    assert e.value.msg_id == "MSG-04" and "사용 가능한 OCR 모델 없음" in e.value.detail
    with pytest.raises(AIUnavailable):
        ai.chat("local", "s", "p")


def test_openai_needs_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    ai = make({})
    assert ai.status()["llm"]["openai"] == {"name": "gpt-4o-mini", "available": False,
                                            "reason": "OPENAI_API_KEY 가 설정되지 않음 (.env)"}


def test_relative_server_path_resolved_from_backend_dir():
    ai = make({})
    unl = next(s for s in ai.ocr_specs if s.name.startswith("unlimited"))
    assert unl.server.endswith("bench/.vendor/llama.cpp/build/bin/llama-server") and "/backend/../" not in unl.server


@pytest.mark.parametrize("schema", [None, {"type": "object"}])
@pytest.mark.parametrize("options", [None, {"max_tokens": 3072, "temperature": 0}])
def test_chat_passes_options_without_summary_defaults(monkeypatch, schema, options):
    from types import SimpleNamespace

    ai = make({})
    captured = {}

    class Client:
        def generate(self, prompt, system, options):
            captured.update(options)
            return SimpleNamespace(text="{}")

    monkeypatch.setattr(ai, "_call", lambda what, spec, fn: fn(Client()))
    ai.chat("local", "system", "document", schema, options=options)
    assert {k: v for k, v in captured.items() if k != "response_format"} == (options or {})
    assert options is None or "response_format" not in options
    if schema:
        assert captured["response_format"]["json_schema"]["schema"] == schema


def test_chat_maps_max_tokens_to_num_predict_for_ollama(monkeypatch):
    from types import SimpleNamespace

    ai = make({"llm": {"local": {"name": "l", "backend": "ollama", "model": "gemma"}}})
    captured = {}

    class Client:
        def generate(self, prompt, system, options):
            captured.update(options)
            return SimpleNamespace(text="{}")

    monkeypatch.setattr(ai, "_call", lambda what, spec, fn: fn(Client()))
    ai.chat("local", "system", "document", options={"max_tokens": 384})
    assert captured == {"num_predict": 384}


def test_chat_warns_when_output_hits_token_limit(monkeypatch, caplog):
    from types import SimpleNamespace

    ai = make({})
    monkeypatch.setattr(ai, "_call", lambda what, spec, fn: SimpleNamespace(text="- 잘린 메", output_tokens=384))
    ai.chat("local", "system", "document", options={"max_tokens": 384})
    assert "잘렸을 수 있음" in caplog.text
