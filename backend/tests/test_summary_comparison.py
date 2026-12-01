"""긴 보고서 비교 스크립트의 실행 계약을 모델·DB 없이 검증한다."""
import json
from pathlib import Path

from app import config
from app.services import ai, summarize


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'bench/results/long_business_summary/run_comparison.py'


def test_comparison_runs_with_fixed_baseline_and_forwards_options(monkeypatch, tmp_path):
    calls = []

    class RecordingAI(ai.FakeAI):
        def __init__(self, cfg):
            pass

        def chat(self, llm, system, prompt, schema=None, options=None):
            calls.append((bool(schema), options))
            return super().chat(llm, system, prompt, schema, options=options)

    cfg = config.load()
    monkeypatch.setattr(config, 'load', lambda: cfg)
    monkeypatch.setattr(ai, 'LocalAI', RecordingAI)
    monkeypatch.chdir(ROOT)
    # 스크립트가 바꾼 프롬프트를 테스트 종료 시 복원한다.
    for key in ('SYSTEM', 'FINAL_PROMPT', 'CHUNK_PROMPT'):
        monkeypatch.setattr(summarize, key, getattr(summarize, key))
    exec(compile(SCRIPT.read_text(), str(SCRIPT), 'exec'),
         {'__name__': '__main__', '__file__': str(tmp_path / SCRIPT.name)})

    settings = json.loads((tmp_path / 'settings.json').read_text())
    recorded = json.loads((SCRIPT.parent / 'settings.json').read_text())
    assert settings['old_revision'] == recorded['old_revision']
    assert settings['old_prompts'] == recorded['old_prompts']
    assert settings['old_prompts'] != settings['new_prompts']
    assert all(options['max_tokens'] == cfg['summary'][
        'final_max_tokens' if final else 'chunk_max_tokens'] for final, options in calls)
    for version in ('old', 'new'):
        result = json.loads((tmp_path / f'{version}_result.json').read_text())
        assert result['summary']['overview']
        recorded_calls = json.loads((tmp_path / f'{version}_calls.json').read_text())
        assert [c['options'] for c in recorded_calls] == [options for _, options in calls[:len(recorded_calls)]]
