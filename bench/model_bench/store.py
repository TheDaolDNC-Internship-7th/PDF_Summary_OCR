"""결과 저장: results/<task>.jsonl 에 한 줄 = 한 번의 실행."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import psutil

from .config import RESULTS_DIR


@lru_cache
def host_info(label: str | None = None) -> dict:
    """장비 사양 (호스트명 등 개인 식별 정보는 기록하지 않는다)."""
    cpu = platform.processor() or platform.machine()
    if platform.system() == "Darwin":
        try:
            cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                                 capture_output=True, text=True, timeout=3).stdout.strip() or cpu
        except Exception:
            pass
    gpu = None
    if shutil.which("nvidia-smi"):
        try:
            gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                                 capture_output=True, text=True, timeout=3).stdout.strip().splitlines()[0]
        except Exception:
            pass
    elif platform.system() == "Darwin" and platform.machine() == "arm64":
        gpu = "Apple Silicon (unified memory)"
    ram_gb = round(psutil.virtual_memory().total / 2**30)
    auto = f"{cpu} / {ram_gb}GB" + (f" / {gpu.split(',')[0]}" if gpu and "Apple" not in gpu else "")
    return {
        "label": os.environ.get("BENCH_HOST") or label or auto,
        "os": f"{platform.system()} {platform.release()}",
        "cpu": cpu, "ram_gb": ram_gb, "gpu": gpu,
    }


def append(task: str, record: dict, results_dir: Path = RESULTS_DIR) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{task}.jsonl"
    record = {"ts": datetime.now().isoformat(timespec="seconds"), **record, "task": task}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def load(task: str | None = None, results_dir: Path = RESULTS_DIR) -> list[dict]:
    files = [results_dir / f"{task}.jsonl"] if task else sorted(results_dir.glob("*.jsonl"))
    rows = []
    for f in files:
        if f.exists():
            rows += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows
