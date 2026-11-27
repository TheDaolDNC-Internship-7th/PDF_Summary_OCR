"""설정 로딩.

- bench.yaml         : 팀 공용 후보·입력·기준 (git 으로 공유)
- models.local.yaml  : 각자 플레이그라운드 '모델 설치' 탭에서 추가한 모델 (git 미포함, 자동 병합)
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .backends import ModelSpec

BENCH_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BENCH_DIR / "bench.yaml"
LOCAL_MODELS_PATH = BENCH_DIR / "models.local.yaml"
RESULTS_DIR = BENCH_DIR / "results"
SAMPLES_DIR = BENCH_DIR / "samples"
TASKS = ("ocr", "embedding", "summary")


def _read(p: Path) -> dict:
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_config(path: Path | str | None = None) -> dict:
    cfg = _read(Path(path) if path else CONFIG_PATH)
    local = _read(LOCAL_MODELS_PATH)
    for task in TASKS:
        extra = local.get(task) or []
        if extra:
            cfg.setdefault(task, {}).setdefault("models", [])
            names = {m.get("name") for m in cfg[task]["models"]}
            cfg[task]["models"] += [dict(m, local=True) for m in extra if m.get("name") not in names]
    return cfg


def add_local_model(task: str, entry: dict) -> None:
    """models.local.yaml 에 모델 추가 (같은 이름이면 교체)."""
    data = _read(LOCAL_MODELS_PATH)
    lst = [m for m in (data.get(task) or []) if m.get("name") != entry["name"]]
    data[task] = lst + [entry]
    LOCAL_MODELS_PATH.write_text("# 플레이그라운드 '모델 설치' 탭에서 추가한 개인 모델 목록 (git 미포함)\n"
                                 + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def remove_local_model(task: str, name: str) -> None:
    data = _read(LOCAL_MODELS_PATH)
    data[task] = [m for m in (data.get(task) or []) if m.get("name") != name]
    LOCAL_MODELS_PATH.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def resolve(p: str | Path) -> Path:
    """설정의 상대경로는 bench/ 기준."""
    p = Path(p).expanduser()
    return p if p.is_absolute() else BENCH_DIR / p


def model_specs(cfg: dict, task: str) -> list[ModelSpec]:
    return [ModelSpec.from_dict(m) for m in cfg.get(task, {}).get("models", [])]


def pick_specs(cfg: dict, task: str, names: list[str] | None) -> list[ModelSpec]:
    """--model 인자 해석: 설정의 name 과 일치하면 그 설정을, 아니면 스펙 문자열로 파싱."""
    configured = model_specs(cfg, task)
    if not names:
        return configured
    by_name = {m.name: m for m in configured}
    return [by_name.get(n) or ModelSpec.parse(n) for n in names]
